"""Runs: start manually, list, inspect (run viewer data), live events (SSE), cancel."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import orjson
from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select
from sse_starlette.sse import EventSourceResponse

from relay.api.deps import tenant_of
from relay.common.errors import InvalidInput, NotFound
from relay.core.runs import TERMINAL, audit, finish_run
from relay.db.models import Approval, OutboxMessage, Run, RunEvent, ToolCall
from relay.db.session import tenant_session
from relay.runtime import AGENTS
from relay.workers.main import AGENTS_Q

router = APIRouter(prefix="/v1/runs", tags=["runs"])


class StartRun(BaseModel):
    agent: str
    trigger: dict[str, Any]


def run_dict(r: Run) -> dict[str, Any]:
    return {"id": str(r.id), "agent": r.agent, "status": r.status, "tainted": r.tainted, "trigger": r.trigger,
            "budget": r.budget, "spent": r.spent, "outcome": r.outcome, "error": r.error,
            "parent_run_id": str(r.parent_run_id) if r.parent_run_id else None,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None, "trace_id": r.trace_id}


def approval_dict(a: Approval) -> dict[str, Any]:
    return {"id": str(a.id), "run_id": str(a.run_id), "kind": a.kind, "status": a.status, "request": a.request,
            "channel": a.channel, "decided_by": a.decided_by, "reason": a.reason,
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "decided_at": a.decided_at.isoformat() if a.decided_at else None}


def outbox_dict(o: OutboxMessage) -> dict[str, Any]:
    return {"id": str(o.id), "run_id": str(o.run_id) if o.run_id else None, "integration": o.integration,
            "action": o.action, "target": o.target, "payload": o.payload, "dry_run": o.dry_run,
            "created_at": o.created_at.isoformat() if o.created_at else None}


async def enqueue(request: Request, tenant_id: str, run_id: uuid.UUID | str, resume: Any = None,
                  job_suffix: str = "0") -> None:
    args: list[Any] = [tenant_id, str(run_id)] + ([resume] if resume is not None else [])
    await request.app.state.arq.enqueue_job("execute_run", *args, _queue_name=AGENTS_Q,
                                            _job_id=f"run:{run_id}:{job_suffix}")


@router.post("", status_code=202)
async def start(body: StartRun, request: Request) -> dict[str, str]:
    if body.agent not in AGENTS:
        raise InvalidInput(f"agent must be one of {sorted(AGENTS)}")
    t = tenant_of(request)
    rid = await request.app.state.rt.start(t, body.agent, body.trigger)
    await enqueue(request, t, rid)
    await audit(t, "api", "run.start", str(rid), {"agent": body.agent})
    return {"run_id": str(rid), "status": "queued"}


@router.get("")
async def list_runs(request: Request, agent: str | None = None, status: str | None = None, limit: int = 50
                    ) -> list[dict[str, Any]]:
    async with tenant_session(tenant_of(request)) as s:
        q = select(Run).order_by(Run.started_at.desc()).limit(min(limit, 500))
        if agent:
            q = q.where(Run.agent == agent)
        if status:
            q = q.where(Run.status == status)
        return [run_dict(r) for r in (await s.execute(q)).scalars()]


@router.get("/{run_id}")
async def get_run(run_id: uuid.UUID, request: Request) -> dict[str, Any]:
    async with tenant_session(tenant_of(request)) as s:
        r = await s.get(Run, run_id)
        if r is None:
            raise NotFound("run not found")
        calls = (await s.execute(select(ToolCall).where(ToolCall.run_id == run_id)
                                 .order_by(ToolCall.created_at))).scalars().all()
        aps = (await s.execute(select(Approval).where(Approval.run_id == run_id)
                               .order_by(Approval.created_at))).scalars().all()
        outbox = (await s.execute(select(OutboxMessage).where(OutboxMessage.run_id == run_id)
                                  .order_by(OutboxMessage.created_at))).scalars().all()
        children = (await s.execute(select(Run).where(Run.parent_run_id == run_id))).scalars().all()
    return {**run_dict(r),
            "tool_calls": [{"tool": c.tool, "class": c.tool_class, "status": c.status, "decision": c.decision,
                            "args": c.args, "result": c.result, "idempotency_key": c.idempotency_key}
                           for c in calls],
            "approvals": [approval_dict(a) for a in aps], "outbox": [outbox_dict(o) for o in outbox],
            "children": [run_dict(c) for c in children]}


@router.get("/{run_id}/events")
async def events(run_id: uuid.UUID, request: Request, after: int = 0, limit: int = 1000) -> list[dict[str, Any]]:
    async with tenant_session(tenant_of(request)) as s:
        rows = (await s.execute(select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.seq > after)
                                .order_by(RunEvent.seq).limit(min(limit, 5000)))).scalars()
        return [{"seq": e.seq, "type": e.type, "payload": e.payload, "tokens": e.tokens, "cost_usd": e.cost_usd,
                 "ts": e.created_at.isoformat()} for e in rows]


@router.get("/{run_id}/stream")
async def stream(run_id: uuid.UUID, request: Request) -> EventSourceResponse:
    """Live events: replay persisted events, then follow Redis pub/sub until ``run_finished``."""
    tenant_of(request)
    redis = request.app.state.rt.redis

    async def gen() -> AsyncIterator[dict[str, str]]:
        pubsub = redis.pubsub()
        await pubsub.subscribe(f"run:{run_id}")  # subscribe first so nothing is lost between replay and follow
        try:
            last, finished = 0, False
            for e in await events(run_id, request, 0, 5000):
                last = e["seq"]
                finished = finished or e["type"] == "run_finished"
                yield {"event": e["type"], "data": orjson.dumps(e, default=str).decode()}
            if finished:
                return
            while not await request.is_disconnected():
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=5.0)
                if msg is None:
                    await asyncio.sleep(0.1)
                    continue
                ev = orjson.loads(msg["data"])
                if ev.get("seq", 0) > last:
                    last = ev["seq"]
                    yield {"event": ev["type"], "data": msg["data"].decode()}
                if ev.get("type") == "run_finished":
                    return
        finally:
            await pubsub.unsubscribe(f"run:{run_id}")
            await pubsub.aclose()

    return EventSourceResponse(gen(), ping=15)


@router.post("/{run_id}/cancel")
async def cancel(run_id: uuid.UUID, request: Request) -> dict[str, str]:
    t = tenant_of(request)
    async with tenant_session(t) as s:
        r = await s.get(Run, run_id)
        if r is None:
            raise NotFound("run not found")
        status = r.status
    if status in TERMINAL:
        return {"status": status}
    await finish_run(t, run_id, "cancelled", outcome={"result": "cancelled by operator"},
                     events=request.app.state.rt.events(t))
    await audit(t, "api", "run.cancel", str(run_id))
    return {"status": "cancelled"}
