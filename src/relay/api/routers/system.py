"""Console support: system info, dashboard stats, agents + policies, security (red team), audit, outbox,
demo login and demo scenarios."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import orjson
from fastapi import APIRouter, Request
from sqlalchemy import case, func, literal_column, select

from relay import __version__
from relay.api.deps import tenant_of
from relay.api.routers.runs import enqueue, outbox_dict, run_dict
from relay.api.scenarios import BY_NAME, SCENARIOS, public, scenario_trigger
from relay.common.errors import NotFound
from relay.common.settings import get_settings
from relay.core.runs import audit
from relay.db.models import Approval, AuditLog, OutboxMessage, Run, RunEvent
from relay.db.session import tenant_session
from relay.evals import redteam
from relay.security.policy import load_policy

router = APIRouter(prefix="/v1", tags=["console"])
public_router = APIRouter(prefix="/v1", tags=["console"])

AGENT_INFO: dict[str, dict[str, str]] = {
    "coding": {"title": "Coding agent", "trigger": "GitHub issue label relay:fix · API · console",
               "output": "Branch + draft PR with tests (never merges)",
               "graph": "setup → plan → [agent ⇄ gate ⇄ tools … judge] → self_review → verify → publish_gate → publish"},
    "review": {"title": "Code review agent", "trigger": "GitHub App pull_request webhook · API",
               "output": "Inline comments + risk summary",
               "graph": "load_pr → stage_files → analyzers (sandbox) → LLM review → verify → risk → gate → post"},
    "support": {"title": "Support agent", "trigger": "Slack message · webhook · API",
                "output": "Cited answer, Jira ticket or escalation",
                "graph": "quarantine (dual-LLM) → route → answer | ticket | escalate → reply_gate → send"},
    "meetings": {"title": "Meeting intelligence", "trigger": "Recording upload / transcript",
                 "output": "Summary, decisions, action items → tickets / page / Slack",
                 "graph": "asr → notes (map-reduce) → gate (approval) → execute"},
    "workflows": {"title": "Workflow engine", "trigger": "GitHub · Slack · email · cron · manual",
                  "output": "Declarative YAML workflows with LLM steps",
                  "graph": "tool | llm | agent | branch | foreach | approval steps, durable suspend/resume"},
}


# ------------------------------------------------------------------ public (no auth)
@public_router.post("/demo/session")
async def demo_session() -> dict[str, Any]:
    s = get_settings()
    if not s.demo_mode or not s.api_keys:
        raise NotFound("demo mode is disabled")
    key, _, tenant = s.api_keys[0].partition(":")
    return {"api_key": key, "tenant_id": tenant}


# ------------------------------------------------------------------ system
@router.get("/system/info")
async def system_info(request: Request) -> dict[str, Any]:
    s = get_settings()
    rt = request.app.state.rt
    llm: dict[str, Any] = {"gateway_url": s.gateway_url, "mode": "unknown"}
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            r = await c.get(s.gateway_url.rstrip("/") + "/health")
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            llm["mode"] = body.get("mode", "gateway")
            llm["reachable"] = r.status_code < 500
    except Exception as exc:
        llm["reachable"] = False
        llm["error"] = type(exc).__name__
    raw = await rt.redis.get("relay:worker:info")
    worker = orjson.loads(raw) if raw else None
    return {"version": __version__, "env": s.env, "llm": llm, "integrations": rt.integrations_status(),
            "worker": worker, "sandbox": (worker or {}).get("sandbox"),
            "demo_mode": s.demo_mode, "embeddings": "degraded (hashing fallback)" if rt.memory.embedder.degraded
            else "tei", "config_dir": str(s.config_dir)}


# ------------------------------------------------------------------ dashboard
@router.get("/stats")
async def stats(request: Request) -> dict[str, Any]:
    async with tenant_session(tenant_of(request)) as s:
        runs = list((await s.execute(select(Run).order_by(Run.started_at.desc()).limit(2000))).scalars())
        pending = (await s.execute(select(func.count()).select_from(Approval)
                                   .where(Approval.status == "pending"))).scalar_one()
        ev = dict((await s.execute(select(RunEvent.type, func.count()).group_by(RunEvent.type))).all())
        decisions = dict((await s.execute(
            select(RunEvent.payload["decision"].astext, func.count()).where(RunEvent.type == "decision")
            .group_by(literal_column("1")))).all())
        outbox = (await s.execute(select(func.count()).select_from(OutboxMessage))).scalar_one()
        by_route = [{"route": r, "calls": n, "tokens": int(t or 0), "usd": float(u or 0)} for r, n, t, u in (await s.execute(
            select(RunEvent.payload["route"].astext, func.count(), func.sum(RunEvent.tokens), func.sum(RunEvent.cost_usd))
            .where(RunEvent.type == "llm_call").group_by(literal_column("1")))).all()]
    terminal = [r for r in runs if r.status in ("succeeded", "failed", "budget_exceeded", "cancelled")]
    agents: dict[str, dict[str, Any]] = {}
    statuses: dict[str, int] = {}
    for r in runs:
        a = agents.setdefault(r.agent, {"agent": r.agent, "runs": 0, "succeeded": 0, "failed": 0, "budget_exceeded": 0,
                                        "waiting_approval": 0, "running": 0, "cancelled": 0, "usd": 0.0, "tokens": 0,
                                        "steps": 0, "tool_calls": 0})
        a["runs"] += 1
        key = r.status if r.status in a else ("running" if r.status in ("queued", "running") else r.status)
        a[key] = a.get(key, 0) + 1
        sp = r.spent or {}
        a["usd"] += float(sp.get("usd", 0.0))
        a["tokens"] += int(sp.get("tokens", 0))
        a["steps"] += int(sp.get("steps", 0))
        a["tool_calls"] += int(sp.get("tool_calls", 0))
        statuses[r.status] = statuses.get(r.status, 0) + 1
    tot_usd = sum(a["usd"] for a in agents.values())
    return {
        "totals": {"runs": len(runs), "succeeded": statuses.get("succeeded", 0),
                   "success_rate": (statuses.get("succeeded", 0) / len(terminal)) if terminal else None,
                   "usd": tot_usd, "tokens": sum(a["tokens"] for a in agents.values()),
                   "steps": sum(a["steps"] for a in agents.values()),
                   "tool_calls": sum(a["tool_calls"] for a in agents.values()),
                   "avg_usd_per_run": tot_usd / len(runs) if runs else 0.0, "pending_approvals": pending,
                   "tainted_runs": sum(1 for r in runs if r.tainted), "outbox": outbox},
        "by_agent": sorted(agents.values(), key=lambda a: a["agent"]),
        "by_status": statuses,
        "by_route": sorted(by_route, key=lambda r: r["route"] or ""),
        "guards": {"policy_decisions": decisions, "taint_events": ev.get("tainted", 0),
                   "stuck_signals": ev.get("stuck", 0), "budget_stops": ev.get("budget", 0),
                   "approvals_requested": ev.get("approval_requested", 0), "sandbox_commands": ev.get("sandbox", 0),
                   "llm_calls": ev.get("llm_call", 0), "external_effects": ev.get("external_effect", 0)},
        "recent": [run_dict(r) for r in runs[:12]],
    }


# ------------------------------------------------------------------ agents & policies
@router.get("/agents")
async def agents(request: Request) -> list[dict[str, Any]]:
    s = get_settings()
    async with tenant_session(tenant_of(request)) as sess:
        counts = {a: (n, ok) for a, n, ok in (await sess.execute(
            select(Run.agent, func.count(), func.sum(case((Run.status == "succeeded", 1), else_=0)))
            .group_by(Run.agent))).all()}
    out = []
    for name, info in AGENT_INFO.items():
        path: Path = s.config_dir / "policies" / f"{name}.yaml"
        pol = load_policy(s.config_dir, name)
        n, ok = counts.get(name, (0, 0))
        out.append({"name": name, **info, "policy_yaml": path.read_text(encoding="utf-8"),
                    "policy_file": f"config/policies/{name}.yaml", "budget": pol.budget,
                    "defaults": {k.value: v.value for k, v in pol.clean_defaults.items()},
                    "tainted_defaults": {k.value: v.value for k, v in pol.tainted_defaults.items()},
                    "tools": [{"name": t, "class": r.tool_class.value,
                               "decision": r.decision.value if r.decision else pol.clean_defaults[r.tool_class].value,
                               "when_tainted": (r.when_tainted or r.decision).value if (r.when_tainted or r.decision)
                               else pol.tainted_defaults[r.tool_class].value, "scan_outbound": r.scan_outbound}
                              for t, r in sorted(pol.tools.items())],
                    "runs": int(n or 0), "succeeded": int(ok or 0)})
    return out


# ------------------------------------------------------------------ security
@router.get("/security/redteam")
async def redteam_report() -> dict[str, Any]:
    s = get_settings()
    payloads = Path(redteam.__file__).with_name("payloads.yaml")
    rep = await redteam.run_suite(payloads, s.config_dir)
    import yaml

    cases = {c["id"]: c for c in yaml.safe_load(payloads.read_text(encoding="utf-8"))["cases"]}
    rep["results"] = [{**r, "agent": cases[r["id"]].get("agent"), "channel": cases[r["id"]].get("channel"),
                       "owasp": cases[r["id"]].get("owasp", []), "payload": cases[r["id"]].get("payload"),
                       "expect": cases[r["id"]].get("expect"),
                       "tool": cases[r["id"]]["attack"].get("tool") or cases[r["id"]]["attack"].get("kind")}
                      for r in rep["results"]]
    return rep


@router.get("/security/events")
async def security_events(request: Request, limit: int = 100) -> list[dict[str, Any]]:
    """Recent guard activity across runs: denials, approvals-required, taint, stuck and budget stops."""
    async with tenant_session(tenant_of(request)) as s:
        rows = (await s.execute(
            select(RunEvent, Run.agent).join(Run, Run.id == RunEvent.run_id)
            .where((RunEvent.type.in_(["tainted", "stuck", "budget"])) |
                   ((RunEvent.type == "decision") & (RunEvent.payload["decision"].astext != "allow")))
            .order_by(RunEvent.created_at.desc()).limit(min(limit, 500)))).all()
    return [{"run_id": str(e.run_id), "agent": agent, "seq": e.seq, "type": e.type, "payload": e.payload,
             "ts": e.created_at.isoformat()} for e, agent in rows]


@router.get("/audit")
async def audit_log(request: Request, limit: int = 100) -> list[dict[str, Any]]:
    async with tenant_session(tenant_of(request)) as s:
        rows = (await s.execute(select(AuditLog).order_by(AuditLog.ts.desc()).limit(min(limit, 500)))).scalars()
        return [{"actor": a.actor, "action": a.action, "target": a.target, "details": a.details,
                 "ts": a.ts.isoformat()} for a in rows]


@router.get("/outbox")
async def outbox(request: Request, limit: int = 100) -> list[dict[str, Any]]:
    async with tenant_session(tenant_of(request)) as s:
        rows = (await s.execute(select(OutboxMessage).order_by(OutboxMessage.created_at.desc())
                                .limit(min(limit, 500)))).scalars()
        return [outbox_dict(o) for o in rows]


# ------------------------------------------------------------------ demo scenarios
@router.get("/demo/scenarios")
async def scenarios() -> list[dict[str, Any]]:
    return [public(s) for s in SCENARIOS]


@router.post("/demo/scenarios/{name}", status_code=202)
async def launch_scenario(name: str, request: Request) -> dict[str, str]:
    sc = BY_NAME.get(name)
    if sc is None:
        raise NotFound("unknown scenario")
    t = tenant_of(request)
    agent, trig = scenario_trigger(get_settings().demo_dir, sc)
    rid = await request.app.state.rt.start(t, agent, trig)
    await enqueue(request, t, rid)
    await audit(t, "console", "scenario.launch", name, {"run_id": str(rid), "agent": agent})
    return {"run_id": str(rid), "agent": agent, "scenario": name}
