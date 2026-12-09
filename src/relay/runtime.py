"""AgentRuntime: builds everything a run needs and drives it (start / resume).

Per run: integrations (real clients when credentials exist, otherwise local fixtures + dry-run
outbox) → MeteredLLM (one ``llm_call`` event per gateway call) → ToolRegistry (only the agent's
tools) → PolicyEngine (agent policy + analyzer ensemble) → ToolRouter (events, idempotency, taint,
budget, stuck) → agent graph → compiled with the Postgres checkpointer (thread_id = run id) →
``run_graph`` (interrupt ⇒ approval row + console + Slack).
"""

from __future__ import annotations

import asyncio
import uuid
from contextlib import asynccontextmanager
from typing import Any

import orjson
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from redis.asyncio import Redis
from sqlalchemy import select

from relay.agents.coding.graph import build_coding_graph
from relay.agents.meetings.graph import build_meeting_graph
from relay.agents.review.graph import build_review_graph
from relay.agents.support.graph import build_support_graph
from relay.agents.workflows.builtins import load_builtin
from relay.agents.workflows.engine import WorkflowContext, WorkflowEngine
from relay.common.logging import get_logger
from relay.common.settings import Settings
from relay.core.budget import Budget, BudgetGuard
from relay.core.events import Event, EventSink, EventType, PostgresEventLog
from relay.core.idempotency import RedisIdempotencyStore
from relay.core.ledger import postgres_ledger
from relay.core.runs import create_run, finish_run, request_approval, run_graph, set_status, tighten_budget
from relay.core.stuck import StuckDetector
from relay.core.toolrouter import ToolRouter
from relay.db.models import Run
from relay.db.session import tenant_session
from relay.integrations.clients import AtlasRAG, Jira, Notion
from relay.integrations.github_app import GitHubApp
from relay.integrations.kb import LocalKnowledgeBase
from relay.integrations.local import DryRunJira, DryRunNotion, DryRunSlack, LocalGitHub, OutboxSink
from relay.integrations.slack import Slack
from relay.llm.client import LLM, GatewayLLM
from relay.llm.metered import MeteredLLM
from relay.memory.embed import Embedder
from relay.memory.store import MemoryStore
from relay.security.analyzers import EnsembleAnalyzer, PatternAnalyzer, PolicyRailsAnalyzer
from relay.security.policy import PolicyEngine, load_policy
from relay.security.taint import TaintState
from relay.tools.base import Tool, ToolContext, ToolRegistry
from relay.tools.builtin import coding_tools
from relay.tools.integration_tools import integration_tools

log = get_logger(__name__)
AGENTS = {"coding", "review", "support", "meetings", "workflows"}


def _pg(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://")


def _tools(*names: str) -> list[Tool]:
    by_name = {t.name: t for t in integration_tools()}
    return [by_name[n] for n in names]


class AgentRuntime:
    def __init__(self, settings: Settings) -> None:
        s = self.s = settings
        self.redis = Redis.from_url(s.redis_url)
        self.llm = GatewayLLM(s)
        self.memory = MemoryStore(Embedder(s.embed_url, s.embed_dim))
        self.github = GitHubApp(s.github_app_id, s.github_private_key.get_secret_value()) \
            if s.github_app_id and s.github_private_key else None
        self.slack = Slack(s.slack_bot_token.get_secret_value()) if s.slack_bot_token else None
        self.jira = Jira(s.jira_url, s.jira_email or "", s.jira_token.get_secret_value(), s.jira_project) \
            if s.jira_url and s.jira_token else None
        self.notion = Notion(s.notion_token.get_secret_value()) if s.notion_token else None
        self.atlas = AtlasRAG(s.atlas_url, s.atlas_key.get_secret_value(), s.atlas_collections) \
            if s.atlas_key.get_secret_value() else None
        self.workflows = load_builtin(s.config_dir)
        self._sandbox_provider: Any = None
        self._setup_lock = asyncio.Lock()
        self._checkpoint_ready = False

    # ------------------------------------------------------------------ helpers
    def integrations_status(self) -> dict[str, str]:
        return {"github": "live" if self.github else "dry-run (demo fixtures)",
                "slack": "live" if self.slack else "dry-run (outbox)",
                "jira": "live" if self.jira else "dry-run (outbox)",
                "notion": "live" if self.notion else "dry-run (outbox)",
                "knowledge_base": "atlas" if self.atlas else "local (demo/kb)"}

    def sandbox_provider(self) -> Any:
        if self._sandbox_provider is None:
            from relay.sandbox.docker_provider import DockerSandboxProvider

            self._sandbox_provider = DockerSandboxProvider(self.s)
        return self._sandbox_provider

    async def publish(self, run_id: uuid.UUID, event: dict[str, Any]) -> None:
        await self.redis.publish(f"run:{run_id}", orjson.dumps(event, default=str))

    def events(self, tenant_id: str) -> PostgresEventLog:
        return PostgresEventLog(tenant_id, self.publish)

    def services(self, tenant_id: str, run_id: uuid.UUID, events: EventSink, llm: LLM) -> dict[str, Any]:
        """Real clients where configured; otherwise demo fixtures (reads) and the outbox (writes)."""
        sink = OutboxSink(tenant_id, run_id, events, dry_run=True)
        return {"github": self.github or LocalGitHub(self.s.demo_dir, sink),
                "slack": self.slack or DryRunSlack(sink),
                "jira": self.jira or DryRunJira(sink, self.s.jira_project, self.s.demo_dir),
                "notion": self.notion or DryRunNotion(sink),
                "atlas": self.atlas or LocalKnowledgeBase(self.s.demo_dir / "kb", llm),
                "notion_parent": self.s.notion_parent_page, "default_channel": "#relay"}

    def notify_approval(self, services: dict[str, Any], run_id: uuid.UUID, agent: str) -> Any:
        async def notify(approval_id: uuid.UUID, request: dict[str, Any]) -> None:
            slack = services.get("slack")
            if slack is not None:
                await slack.request_approval(self.s.slack_approvals_channel, str(approval_id), str(run_id),
                                             agent, request)
        return notify

    def _router(self, agent: str, tenant_id: str, run_id: uuid.UUID, tools: list[Tool], budget: dict[str, Any],
                events: EventSink, services: dict[str, Any], sandbox: Any = None, dry_run: bool = False) -> ToolRouter:
        policy = load_policy(self.s.config_dir, agent)
        engine = PolicyEngine(policy, EnsembleAnalyzer([PatternAnalyzer(), PolicyRailsAnalyzer()]))
        registry = ToolRegistry().add(*tools)
        ctx = ToolContext(run_id=run_id, tenant_id=tenant_id, sandbox=sandbox, dry_run=dry_run, services=services)
        return ToolRouter(registry, engine, ctx, events, RedisIdempotencyStore(self.redis), TaintState(),
                          BudgetGuard(Budget.from_dict(budget or policy.budget)), StuckDetector(),
                          ledger=postgres_ledger(tenant_id, run_id))

    @staticmethod
    def _hook_sandbox(sandbox: Any, events: EventSink, run_id: uuid.UUID) -> None:
        async def on_exec(cmd: str, r: Any, ms: float) -> None:
            await events.append(run_id, Event(EventType.SANDBOX, {
                "cmd": cmd[:2000], "exit_code": r.exit_code, "timed_out": r.timed_out,
                "duration_ms": round(ms, 1), "output": r.output[-1500:]}))
        if hasattr(sandbox, "on_exec"):
            sandbox.on_exec = on_exec

    async def ensure_checkpointer(self) -> None:
        """Create/migrate the checkpoint tables once per process. Doing it per run raced: concurrent
        first runs all inserted the same checkpoint_migrations rows (UniqueViolation)."""
        async with self._setup_lock:
            if self._checkpoint_ready:
                return
            async with AsyncPostgresSaver.from_conn_string(_pg(self.s.database_admin_url)) as saver:
                await saver.setup()
            self._checkpoint_ready = True

    @asynccontextmanager
    async def _checkpointer(self):  # type: ignore[no-untyped-def]
        await self.ensure_checkpointer()
        async with AsyncPostgresSaver.from_conn_string(_pg(self.s.database_admin_url)) as saver:
            yield saver

    # ------------------------------------------------------------------ entry points
    async def start(self, tenant_id: str, agent: str, trigger: dict[str, Any], *, tainted: bool = False,
                    parent: uuid.UUID | None = None) -> uuid.UUID:
        if agent not in AGENTS:
            raise ValueError(f"unknown agent {agent}")
        budget = tighten_budget(load_policy(self.s.config_dir, agent).budget, trigger.get("budget"))
        if agent == "workflows" and trigger.get("workflow") in self.workflows:
            budget = tighten_budget(budget, {"usd": self.workflows[trigger["workflow"]].budget_usd})
        return await create_run(tenant_id, agent, trigger, budget, parent, tainted=tainted)

    async def execute(self, tenant_id: str, run_id: uuid.UUID, resume: Any = None) -> dict[str, Any]:
        async with tenant_session(tenant_id) as s:
            run = (await s.execute(select(Run).where(Run.id == run_id))).scalar_one()
        agent, trig = run.agent, dict(run.trigger)
        if run.status in ("cancelled", "succeeded", "failed", "budget_exceeded"):
            return {"status": run.status, "skipped": True}
        events = self.events(tenant_id)
        llm = MeteredLLM(self.llm, events, run_id)
        svc = self.services(tenant_id, run_id, events, llm)
        if run.status == "queued" and resume is None:
            await events.append(run_id, Event(EventType.RUN_STARTED, {"agent": agent, "budget": run.budget,
                                                                      "tainted": run.tainted}))
        if agent == "workflows":
            return await self._execute_workflow(tenant_id, run, resume, events, llm, svc)
        sandbox = None
        res: dict[str, Any] | None = None
        try:
            if agent == "coding":
                sandbox = await self.sandbox_provider().acquire(str(run_id), reuse_key=trig.get("reuse_key"))
                self._hook_sandbox(sandbox, events, run_id)
                router = self._router(agent, tenant_id, run_id, coding_tools() + _tools("kb_search"), run.budget,
                                      events, {**svc, "test_command": trig.get("test_command")
                                               or "python -m pytest -q -x -p no:cacheprovider"}, sandbox)
                episodes = await self.memory.similar_episodes(tenant_id, "coding", str(trig.get("title", "")))
                pb = await self.memory.active_playbook(tenant_id, "coding")
                graph = build_coding_graph(llm=llm, router=router, github=svc["github"], sandbox=sandbox,
                                           tenant_id=tenant_id, require_plan_approval=bool(trig.get("plan_approval")),
                                           dry_run=bool(trig.get("dry_run")), episodes=episodes,
                                           playbook=pb[1] if pb else None)
                inputs = {"repo": trig["repo"], "issue_number": trig["issue_number"],
                          "installation_id": trig.get("installation_id") or 0,
                          "base_branch": trig.get("base_branch", "main")}
            elif agent == "review":
                sandbox = await self.sandbox_provider().acquire(str(run_id))
                self._hook_sandbox(sandbox, events, run_id)
                router = self._router(agent, tenant_id, run_id, [], run.budget, events, svc, sandbox)
                graph = build_review_graph(llm=llm, github=svc["github"], sandbox=sandbox, engine=router.engine,
                                           events=events, idem=router.idem, run_id=run_id, tenant_id=tenant_id,
                                           dry_run=bool(trig.get("dry_run")))
                inputs = {"repo": trig["repo"], "number": trig["number"],
                          "installation_id": trig.get("installation_id") or 0}
            elif agent == "support":
                router = self._router(agent, tenant_id, run_id, _tools("kb_search"), run.budget, events, svc)
                graph = build_support_graph(llm=llm, atlas=svc["atlas"], jira=svc["jira"], slack=svc["slack"],
                                            engine=router.engine, events=events, idem=router.idem,
                                            run_id=run_id, tenant_id=tenant_id, dry_run=bool(trig.get("dry_run")))
                inputs = {k: trig.get(k, "") for k in ("channel", "thread_id", "customer", "raw_message")}
            else:  # meetings
                router = self._router(agent, tenant_id, run_id,
                                      _tools("create_ticket", "create_notion_page", "post_slack"),
                                      run.budget, events, svc)
                graph = build_meeting_graph(llm=llm, router=router, tenant_id=tenant_id,
                                            hf_token=trig.get("hf_token"))
                inputs = {"audio_path": trig.get("audio_path", ""), "attendees": trig.get("attendees", []),
                          "transcript": trig.get("transcript", [])}
            async with self._checkpointer() as saver:
                app = graph.compile(checkpointer=saver)
                res = await run_graph(app, tenant_id=tenant_id, run_id=run_id, inputs=inputs, resume=resume,
                                      notify=self.notify_approval(svc, run_id, agent), events=events)
            return res
        except Exception as exc:
            log.exception("run_failed", run_id=str(run_id), agent=agent)
            await finish_run(tenant_id, run_id, "failed", outcome={"result": f"{type(exc).__name__}: {exc}"[:2000]},
                             events=events, error=f"{type(exc).__name__}: {exc}")
            raise
        finally:
            if sandbox is not None:
                # waiting for a human: keep the workspace (paused) so the resumed run continues in it;
                # coding follow-ups on the same PR (reuse_key) also keep it; everything else is destroyed
                if (res or {}).get("status") == "waiting_approval" or (agent == "coding" and trig.get("reuse_key")):
                    await sandbox.pause()
                else:
                    await sandbox.destroy()

    async def _execute_workflow(self, tenant_id: str, run: Run, resume: Any, events: EventSink, llm: LLM,
                                svc: dict[str, Any]) -> dict[str, Any]:
        spec = self.workflows[run.trigger["workflow"]]
        state = dict(run.state or {})
        ctx = WorkflowContext.from_state(state or {"event": run.trigger.get("event", {})})
        if resume is not None and state.get("suspended_step"):
            ctx.approvals[state["suspended_step"]] = bool(resume.get("approved"))
        router = self._router("workflows", tenant_id, run.id,
                              _tools("post_slack", "jira_transition", "create_ticket", "jira_search",
                                     "github_search_prs", "github_recent_deploys", "kb_search"),
                              run.budget, events, {**svc, "repo": run.trigger.get("repo")})
        if run.tainted:
            router.taint.mark("trigger_event")

        async def persist(st: dict[str, Any]) -> None:
            await set_status(tenant_id, run.id, "running", state=st)

        async def on_step(step_id: str, kind: str, status: str, output: Any) -> None:
            await events.append(run.id, Event(EventType.PHASE, {"phase": "step", "step": step_id, "kind": kind,
                                                                "status": status, "output": str(output)[:1500]}))

        async def run_agent(name: str, payload: dict[str, Any]) -> dict[str, Any]:
            child = await self.start(tenant_id, name, payload, tainted=run.tainted, parent=run.id)
            out = await self.execute(tenant_id, child)
            async with tenant_session(tenant_id) as s:
                child_run = await s.get(Run, child)
                outcome = dict(child_run.outcome or {}) if child_run else {}
            return {"run_id": str(child), **out, **{k: v for k, v in outcome.items() if k not in out}}

        engine = WorkflowEngine(spec, router=router, llm=llm, run_agent=run_agent, persist=persist,
                                tenant_id=tenant_id, on_step=on_step)
        await set_status(tenant_id, run.id, "running")
        try:
            res = await engine.run(ctx)
        except Exception as exc:
            await finish_run(tenant_id, run.id, "failed", outcome={"result": str(exc)[:2000]}, events=events,
                             error=str(exc))
            raise
        if res["status"] == "suspended":
            await set_status(tenant_id, run.id, "running", state={**ctx.to_state(), "suspended_step": res["step"]})
            approval_id = await request_approval(tenant_id, run.id, res["step"], "workflow_step", res["request"],
                                                 events, self.notify_approval(svc, run.id, f"workflow:{spec.name}"))
            return {"status": "waiting_approval", "approval_id": str(approval_id)}
        status = "succeeded" if res["status"] == "succeeded" else "failed"
        await set_status(tenant_id, run.id, "running", state=ctx.to_state())
        await finish_run(tenant_id, run.id, status, events=events, tainted=router.taint.tainted,
                         guard=router.budget.spent.to_dict(),
                         outcome={"status": res["status"], "error": res.get("error"), "steps": ctx.steps,
                                  "result": res.get("error") or f"{len(ctx.steps)} step outputs"})
        return {"status": status}

    async def aclose(self) -> None:
        await self.llm.aclose()
        await self.redis.aclose()
