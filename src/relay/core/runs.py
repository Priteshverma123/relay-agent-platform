"""Run lifecycle persistence + the durable graph runner (checkpoint, interrupt → approval, resume).

    queued → running → (waiting_approval ↔ running) → succeeded | failed | budget_exceeded | cancelled

``runs.spent`` is a projection of the event log: tokens and cost come from ``llm_call`` events,
tool calls from ``action`` events, sandbox commands from ``sandbox`` events.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from langgraph.types import Command
from sqlalchemy import case, func, select, update

from relay.common.logging import get_logger, redact
from relay.common.telemetry import current_trace_id
from relay.core.events import Event, EventSink, EventType
from relay.db.models import Approval, AuditLog, Run, RunEvent
from relay.db.session import tenant_session

log = get_logger(__name__)
TERMINAL = {"succeeded", "failed", "budget_exceeded", "cancelled"}
# graph-level status → run status
FINAL_STATUS = {"done": "succeeded", "partial": "budget_exceeded", "aborted": "failed", "failed": "failed"}
OUTCOME_KEYS = ("result", "status", "outcome", "pr_url", "findings", "risk", "summary", "posted", "plan",
                "tests_passed", "test_output", "diff", "review", "ticket", "reply", "confidence", "citations",
                "jira_key", "approved", "answer", "planned", "stuck_signals")


def tighten_budget(policy_budget: dict[str, Any], override: dict[str, Any] | None) -> dict[str, Any]:
    """A trigger may lower (never raise) the policy budget for one run."""
    out = dict(policy_budget)
    for k, v in (override or {}).items():
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        out[k] = min(float(out[k]), v) if k in out else v
    return out


async def create_run(tenant_id: str, agent: str, trigger: dict[str, Any], budget: dict[str, Any],
                     parent: uuid.UUID | None = None, *, tainted: bool = False) -> uuid.UUID:
    rid = uuid.uuid4()
    async with tenant_session(tenant_id) as s:
        s.add(Run(id=rid, tenant_id=uuid.UUID(tenant_id), agent=agent, trigger=redact(trigger), budget=budget,
                  status="queued", parent_run_id=parent, trace_id=current_trace_id(), tainted=tainted))
    return rid


async def set_status(tenant_id: str, run_id: uuid.UUID, status: str, **fields: Any) -> None:
    values: dict[str, Any] = {"status": status, **fields}
    if status in TERMINAL:
        values["finished_at"] = datetime.now(UTC)
    async with tenant_session(tenant_id) as s:
        await s.execute(update(Run).where(Run.id == run_id).values(**values))


async def get_status(tenant_id: str, run_id: uuid.UUID) -> str | None:
    async with tenant_session(tenant_id) as s:
        return (await s.execute(select(Run.status).where(Run.id == run_id))).scalar_one_or_none()


async def derive_spent(tenant_id: str, run_id: uuid.UUID, guard: dict[str, Any] | None = None) -> dict[str, Any]:
    """Aggregate the run's event log into the ``spent`` projection shown in the console."""
    async with tenant_session(tenant_id) as s:
        row = (await s.execute(select(
            func.coalesce(func.sum(case((RunEvent.type == "llm_call", RunEvent.cost_usd), else_=0.0)), 0.0),
            func.coalesce(func.sum(case((RunEvent.type == "llm_call", RunEvent.tokens), else_=0)), 0),
            func.count().filter(RunEvent.type == "llm_call"),
            func.count().filter(RunEvent.type == "action"),
            func.count().filter(RunEvent.type == "sandbox"),
        ).where(RunEvent.run_id == run_id))).one()
        run = await s.get(Run, run_id)
    wall = 0.0
    if run is not None and run.started_at is not None:
        wall = (datetime.now(UTC) - run.started_at).total_seconds()
    out = {"usd": round(float(row[0]), 6), "tokens": int(row[1]), "llm_calls": int(row[2]), "steps": int(row[2]),
           "tool_calls": int(row[3]), "sandbox_commands": int(row[4]), "wall_s": round(wall, 1)}
    if guard:
        out["guard"] = guard
    return out


async def audit(tenant_id: str, actor: str, action: str, target: str, details: dict[str, Any] | None = None) -> None:
    async with tenant_session(tenant_id) as s:
        s.add(AuditLog(tenant_id=uuid.UUID(tenant_id), actor=actor, action=action, target=target,
                       details=redact(details or {})))


async def pending_interrupt(app: Any, config: dict[str, Any]) -> dict[str, Any] | None:
    snap = await app.aget_state(config)
    for task in getattr(snap, "tasks", ()) or ():
        for intr in getattr(task, "interrupts", ()) or ():
            return {"value": intr.value, "id": getattr(intr, "id", None) or getattr(intr, "interrupt_id", None)}
    return None


async def request_approval(tenant_id: str, run_id: uuid.UUID, key: str, kind: str, request: dict[str, Any],
                           events: EventSink | None, notify: Any = None) -> uuid.UUID:
    """Create the approval row (idempotent per interrupt), mark the run waiting, emit the event, notify."""
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"{run_id}:{key}")
    created = False
    async with tenant_session(tenant_id) as s:
        if await s.get(Approval, approval_id) is None:
            s.add(Approval(id=approval_id, tenant_id=uuid.UUID(tenant_id), run_id=run_id, kind=kind,
                           request=redact(request), channel="console+slack"))
            created = True
    await set_status(tenant_id, run_id, "waiting_approval", spent=await derive_spent(tenant_id, run_id))
    if created and events is not None:
        await events.append(run_id, Event(EventType.APPROVAL_REQUESTED, {"approval_id": str(approval_id), "kind": kind,
                                                                         "request": request}))
    if created and notify:
        try:
            await notify(approval_id, request)
        except Exception:
            log.warning("approval_notify_failed", exc_info=True)
    return approval_id


async def finish_run(tenant_id: str, run_id: uuid.UUID, status: str, *, outcome: dict[str, Any],
                     events: EventSink | None, guard: dict[str, Any] | None = None, tainted: bool | None = None,
                     error: str | None = None) -> None:
    if await get_status(tenant_id, run_id) == "cancelled":
        return
    fields: dict[str, Any] = {"outcome": redact(outcome), "spent": await derive_spent(tenant_id, run_id, guard)}
    if tainted is not None:
        fields["tainted"] = tainted
    if error is not None:
        fields["error"] = error[:2000]
    if events is not None:
        await events.append(run_id, Event(EventType.RUN_FINISHED, {"status": status,
                                                                   "result": str(outcome.get("result", ""))[:4000]}))
    await set_status(tenant_id, run_id, status, **fields)


async def run_graph(app: Any, *, tenant_id: str, run_id: uuid.UUID, inputs: dict[str, Any] | None,
                    resume: Any = None, notify: Any = None, events: EventSink | None = None) -> dict[str, Any]:
    """Drive a compiled graph until it finishes or pauses on an interrupt.

    On interrupt an ``approvals`` row is created (idempotent per interrupt id) and ``notify``
    (e.g. Slack) is called; the API's approval endpoint later re-enqueues with ``resume``.
    """
    config = {"configurable": {"thread_id": str(run_id)}, "recursion_limit": 250}
    await set_status(tenant_id, run_id, "running")
    payload = Command(resume=resume) if resume is not None else inputs
    state = await app.ainvoke(payload, config=config)
    intr = await pending_interrupt(app, config)
    if intr is not None:
        value = intr["value"] if isinstance(intr["value"], dict) else {"value": intr["value"]}
        approval_id = await request_approval(tenant_id, run_id, str(intr["id"] or intr["value"]),
                                             str(value.get("kind", "tool_calls")), value, events, notify)
        return {"status": "waiting_approval", "approval_id": str(approval_id)}
    status = state.get("status", "done")
    final = FINAL_STATUS.get(status, "succeeded")
    await finish_run(tenant_id, run_id, final, outcome={k: v for k, v in state.items() if k in OUTCOME_KEYS},
                     events=events, guard=state.get("spent"), tainted=bool(state.get("tainted")))
    return {"status": final, "result": state.get("result")}


async def decide_approval(tenant_id: str, approval_id: uuid.UUID, *, approved: bool, actor: str,
                          approved_calls: list[str] | None = None, reason: str | None = None,
                          hint: str | None = None, events: EventSink | None = None) -> tuple[uuid.UUID, dict[str, Any]]:
    """Records the human decision and returns (run_id, resume_value) for the worker."""
    async with tenant_session(tenant_id) as s:
        ap = await s.get(Approval, approval_id)
        if ap is None or ap.status != "pending":
            raise ValueError("approval not found or already decided")
        ap.status = "approved" if approved else "rejected"
        ap.decided_by, ap.reason, ap.decided_at = actor, reason, datetime.now(UTC)
        kind, req, run_id = ap.kind, ap.request, ap.run_id
    await audit(tenant_id, actor, f"approval.{'approve' if approved else 'reject'}", str(approval_id),
                {"run_id": str(run_id), "reason": reason, "kind": kind})
    if kind == "tool_calls":
        all_ids = [c["call_id"] for c in req.get("calls", [])]
        resume: dict[str, Any] = {"approved": (approved_calls if approved_calls is not None else all_ids)
                                  if approved else []}
    elif kind == "stuck":
        resume = {"abort": not approved, "hint": hint}
    else:
        resume = {"approved": approved, "reason": reason, "edits": hint}
    if events is not None:
        await events.append(run_id, Event(EventType.APPROVAL_DECIDED, {
            "approval_id": str(approval_id), "kind": kind, "approved": approved, "actor": actor, "reason": reason,
            "hint": hint}))
    return run_id, resume


async def list_runs(tenant_id: str, limit: int = 50, agent: str | None = None) -> list[Run]:
    async with tenant_session(tenant_id) as s:
        q = select(Run).order_by(Run.started_at.desc()).limit(limit)
        if agent:
            q = q.where(Run.agent == agent)
        return list((await s.execute(q)).scalars())
