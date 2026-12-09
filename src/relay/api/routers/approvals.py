"""Human-in-the-loop approvals. The console answers them here; Slack buttons (when Slack is configured)
hit /webhooks/slack/interactions and end up in the same ``decide_approval``."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from relay.api.deps import tenant_of
from relay.api.routers.runs import approval_dict, enqueue
from relay.common.errors import Conflict
from relay.core.runs import decide_approval
from relay.db.models import Approval, Run
from relay.db.session import tenant_session

router = APIRouter(prefix="/v1/approvals", tags=["approvals"])


class Decision(BaseModel):
    approved: bool
    actor: str = Field(min_length=1, max_length=200)
    reason: str | None = None
    approved_calls: list[str] | None = Field(None, description="approve only a subset of tool calls")
    hint: str | None = Field(None, description="guidance for a stuck agent / plan edits")


@router.get("")
async def list_approvals(request: Request, status: str = "pending", limit: int = 200) -> list[dict[str, Any]]:
    async with tenant_session(tenant_of(request)) as s:
        q = select(Approval, Run.agent, Run.trigger, Run.tainted).join(Run, Run.id == Approval.run_id)
        if status != "all":
            q = q.where(Approval.status == status)
        rows = (await s.execute(q.order_by(Approval.created_at.desc()).limit(min(limit, 500)))).all()
        return [{**approval_dict(a), "agent": agent, "trigger": trig, "run_tainted": tainted}
                for a, agent, trig, tainted in rows]


@router.post("/{approval_id}")
async def decide(approval_id: uuid.UUID, body: Decision, request: Request) -> dict[str, str]:
    t = tenant_of(request)
    try:
        run_id, resume = await decide_approval(t, approval_id, approved=body.approved, actor=f"console:{body.actor}",
                                               approved_calls=body.approved_calls, reason=body.reason, hint=body.hint,
                                               events=request.app.state.rt.events(t))
    except ValueError as exc:
        raise Conflict(str(exc)) from exc
    await enqueue(request, t, run_id, resume, job_suffix=str(approval_id))
    return {"status": "resumed", "run_id": str(run_id)}
