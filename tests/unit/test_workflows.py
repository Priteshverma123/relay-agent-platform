"""Workflow spec (YAML quirks, lint) and engine (templating, foreach, approvals suspend/resume, errors)."""

import json
from pathlib import Path

import pytest
import yaml

from relay.agents.workflows.builtins import load_builtin, matches
from relay.agents.workflows.engine import WorkflowContext, WorkflowEngine, render
from relay.agents.workflows.spec import WorkflowSpec, lint
from relay.llm.client import LLMResponse, ScriptedLLM
from relay.runtime import AGENTS
from relay.tools.integration_tools import integration_tools
from tests.conftest import Counter, echo_tool, make_policy, make_router

TOOLS = {t.name for t in integration_tools()}


def test_bare_on_key_is_not_parsed_as_boolean():
    spec = WorkflowSpec.model_validate(yaml.safe_load("name: x\non:\n  manual: true\nsteps:\n  - {id: a, tool: post_slack}"))
    assert spec.on.manual is True


def test_builtin_workflows_load_and_lint_clean(config_dir: Path):
    specs = load_builtin(config_dir)
    assert len(specs) == 5
    for s in specs.values():
        assert lint(s, TOOLS, AGENTS) == [], s.name


def test_lint_catches_forward_refs_unknown_tools_and_duplicates():
    spec = WorkflowSpec.model_validate({"name": "bad", "on": {"manual": True}, "steps": [
        {"id": "a", "tool": "post_slack", "args": {"text": "{{ steps.b.output }}"}},
        {"id": "b", "tool": "launch_missiles"}, {"id": "a", "tool": "post_slack"}]})
    errs = lint(spec, TOOLS, AGENTS)
    assert any("before it runs" in e for e in errs)
    assert any("unknown tool 'launch_missiles'" in e for e in errs)
    assert any("duplicate step id 'a'" in e for e in errs)


def test_trigger_matching_with_condition(config_dir: Path):
    spec = load_builtin(config_dir)["pr-merged-release-notes"]
    assert matches(spec, "github", "pull_request.closed", {"pull_request": {"merged": True}})
    assert not matches(spec, "github", "pull_request.closed", {"pull_request": {"merged": False}})


def test_render_keeps_native_types():
    v = {"steps": {"k": {"keys": ["A-1", "B-2"]}}}
    assert render("{{ steps.k['keys'] }}", v) == ["A-1", "B-2"]
    assert render("n={{ steps.k['keys'] | length }}", v) == "n=2"


def _llm():
    def fn(route, messages, tools, rf):
        name = rf["json_schema"]["name"]
        if name == "keys":
            return LLMResponse(json.dumps({"keys": ["OPS-1", "OPS-2"]}), usage={"prompt_tokens": 5, "completion_tokens": 5})
        return LLMResponse(json.dumps({"text": "release note"}))
    return ScriptedLLM(fn=fn)


SPEC = {"name": "wf", "on": {"manual": True}, "steps": [
    {"id": "keys", "kind": "llm", "llm": {"prompt": "x", "output_schema": {
        "type": "object", "properties": {"keys": {"type": "array", "items": {"type": "string"}}}, "required": ["keys"]}}},
    {"id": "each", "kind": "foreach", "items": "steps.keys['keys']", "steps": [
        {"id": "move", "tool": "jira_transition", "args": {"key": "{{ item }}"}}]},
    {"id": "ok", "kind": "approval", "message": "Post {{ steps.keys['keys'] | length }} keys?"},
    {"id": "post", "tool": "post_slack", "args": {"text": "done"}}]}


async def test_engine_foreach_suspends_on_approval_then_resumes_without_repeating():
    c = Counter()
    router = make_router(make_policy(jira_transition="write_internal", post_slack="write_internal"),
                         [echo_tool("jira_transition", c), echo_tool("post_slack", c)])
    saved: list[dict] = []

    async def persist(st):
        saved.append(st)

    eng = WorkflowEngine(WorkflowSpec.model_validate(SPEC), router=router, llm=_llm(), persist=persist)
    ctx = WorkflowContext()
    res = await eng.run(ctx)
    assert res["status"] == "suspended" and res["step"] == "ok"
    assert res["request"]["message"] == "Post 2 keys?"
    assert c.calls == 2  # both transitions ran
    ctx2 = WorkflowContext.from_state(saved[-1])
    ctx2.approvals["ok"] = True
    res2 = await eng.run(ctx2)
    assert res2["status"] == "succeeded"
    assert c.calls == 3  # transitions were not repeated on resume, only the post ran


async def test_engine_rejected_approval_fails_and_runs_on_error_handler():
    spec = WorkflowSpec.model_validate({**SPEC, "on_error": [{"id": "alert", "tool": "post_slack", "args": {"text": "{{ error }}"}}]})
    c = Counter()
    router = make_router(make_policy(jira_transition="write_internal", post_slack="write_internal"),
                         [echo_tool("jira_transition", c), echo_tool("post_slack", c)])
    ctx = WorkflowContext(approvals={"ok": False})
    res = await WorkflowEngine(spec, router=router, llm=_llm()).run(ctx)
    assert res["status"] == "failed" and "rejected" in res["error"]
    assert "alert" in ctx.steps


async def test_engine_policy_approve_suspends_tool_step():
    router = make_router(make_policy(post_slack="write_external"), [echo_tool("post_slack")])
    spec = WorkflowSpec.model_validate({"name": "p", "on": {"manual": True}, "steps": [
        {"id": "post", "tool": "post_slack", "args": {"text": "hi"}}]})
    res = await WorkflowEngine(spec, router=router, llm=_llm()).run(WorkflowContext())
    assert res["status"] == "suspended" and res["request"]["kind"] == "tool_calls"


@pytest.mark.parametrize("bad", ["name: X\non: {manual: true}\nsteps: []", "name: ok\nsteps: []"])
def test_invalid_specs_rejected(bad):
    with pytest.raises(ValueError):
        WorkflowSpec.model_validate(yaml.safe_load(bad))
