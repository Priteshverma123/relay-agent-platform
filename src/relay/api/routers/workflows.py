"""Workflows: list built-ins, view YAML, lint specs, register custom specs (versioned), trigger manually."""

from __future__ import annotations

import uuid
from typing import Any

import yaml
from fastapi import APIRouter, Body, Request
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select

from relay.agents.workflows.spec import WorkflowSpec, json_schema, lint
from relay.api.deps import tenant_of
from relay.api.routers.runs import enqueue
from relay.common.errors import InvalidInput, NotFound
from relay.common.settings import get_settings
from relay.core.runs import audit
from relay.db.models import Workflow
from relay.db.session import tenant_session
from relay.runtime import AGENTS
from relay.tools.integration_tools import integration_tools

router = APIRouter(prefix="/v1/workflows", tags=["workflows"])
KNOWN_TOOLS = {t.name for t in integration_tools()}


class SpecBody(BaseModel):
    yaml: str


def _parse(text: str) -> WorkflowSpec:
    try:
        return WorkflowSpec.model_validate(yaml.safe_load(text))
    except (ValidationError, yaml.YAMLError, TypeError) as exc:
        raise InvalidInput("invalid workflow spec", details={"errors": str(exc)[:2000]}) from exc


def _trigger_label(spec: WorkflowSpec) -> str:
    on = spec.on
    parts = [f"{k}: {v}" for k, v in (("github", on.github), ("slack", on.slack), ("email", on.email),
                                      ("jira", on.jira), ("cron", on.cron)) if v]
    if on.manual:
        parts.append("manual")
    return " · ".join(parts) or "none"


def _yaml_text(name: str) -> str | None:
    for f in sorted((get_settings().config_dir / "workflows").glob("*.yaml")):
        text = f.read_text(encoding="utf-8")
        if (yaml.safe_load(text) or {}).get("name") == name:
            return text
    return None


def _count_steps(steps: list[Any]) -> int:
    return sum(1 + _count_steps(s.then) + _count_steps(s.otherwise) + _count_steps(s.steps) for s in steps)


@router.get("/schema")
async def schema() -> dict[str, Any]:
    return json_schema()


@router.get("")
async def list_workflows(request: Request) -> list[dict[str, Any]]:
    out = [{"name": s.name, "description": s.description, "trigger": s.on.model_dump(exclude_none=True, by_alias=True),
            "trigger_label": _trigger_label(s), "steps": _count_steps(s.steps), "budget_usd": s.budget_usd,
            "kinds": sorted({st.kind for st in s.steps}), "source": "builtin"}
           for s in request.app.state.rt.workflows.values()]
    names = {o["name"] for o in out}
    async with tenant_session(tenant_of(request)) as s:
        for w in (await s.execute(select(Workflow).where(Workflow.enabled))).scalars():
            if w.name not in names:
                out.append({"name": w.name, "version": w.version, "source": "custom",
                            "description": w.spec.get("description", "")})
    return out


@router.get("/{name}")
async def get_workflow(name: str, request: Request) -> dict[str, Any]:
    spec = request.app.state.rt.workflows.get(name)
    if spec is None:
        raise NotFound("workflow not found")
    text = _yaml_text(name) or yaml.safe_dump(spec.model_dump(by_alias=True, exclude_none=True), sort_keys=False)
    return {"name": name, "description": spec.description, "yaml": text, "trigger_label": _trigger_label(spec),
            "lint": lint(spec, KNOWN_TOOLS, AGENTS), "spec": spec.model_dump(by_alias=True, exclude_none=True)}


@router.post("/lint")
async def lint_spec(body: SpecBody) -> dict[str, Any]:
    try:
        spec = WorkflowSpec.model_validate(yaml.safe_load(body.yaml))
    except (ValidationError, yaml.YAMLError, TypeError) as exc:
        return {"valid": False, "errors": [str(exc)[:2000]], "stage": "schema"}
    errors = lint(spec, KNOWN_TOOLS, AGENTS)
    return {"valid": not errors, "errors": errors, "stage": "lint", "name": spec.name, "steps": _count_steps(spec.steps)}


@router.post("", status_code=201)
async def register(body: SpecBody, request: Request) -> dict[str, Any]:
    spec = _parse(body.yaml)
    if errors := lint(spec, KNOWN_TOOLS, AGENTS):
        raise InvalidInput("workflow failed lint", details={"errors": errors})
    t = tenant_of(request)
    async with tenant_session(t) as s:
        latest = (await s.execute(select(func.max(Workflow.version)).where(Workflow.name == spec.name))).scalar() or 0
        s.add(Workflow(tenant_id=uuid.UUID(t), name=spec.name, version=latest + 1,
                       spec=spec.model_dump(by_alias=True)))
    request.app.state.rt.workflows[spec.name] = spec
    await audit(t, "api", "workflow.register", spec.name, {"version": latest + 1})
    return {"name": spec.name, "version": latest + 1}


@router.post("/{name}/run", status_code=202)
async def trigger(name: str, request: Request, event: dict[str, Any] | None = Body(None)) -> dict[str, str]:
    if name not in request.app.state.rt.workflows:
        raise NotFound("workflow not found")
    t = tenant_of(request)
    rid = await request.app.state.rt.start(t, "workflows", {"workflow": name, "event": event or {},
                                                            "repo": (event or {}).get("repo"), "source": "manual"})
    await enqueue(request, t, rid)
    await audit(t, "api", "workflow.run", name, {"run_id": str(rid)})
    return {"run_id": str(rid)}
