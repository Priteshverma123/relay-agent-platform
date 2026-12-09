"""End-to-end smoke test against the running Docker stack (numbered checks, exit 1 on any failure).

    docker compose up -d --build --wait
    uv run python scripts/smoke_e2e.py [--api http://localhost:28000] [--console http://localhost:3002]
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx

TERMINAL = {"succeeded", "failed", "budget_exceeded", "cancelled"}
results: list[tuple[int, str, bool, str]] = []


def check(name: str, fn: Callable[[], Any]) -> Any:
    n = len(results) + 1
    try:
        out = fn()
        ok, detail = (out if isinstance(out, tuple) else (bool(out), ""))
    except Exception as exc:  # a failing check must not stop the rest
        ok, detail, out = False, f"{type(exc).__name__}: {exc}", None
    results.append((n, name, ok, str(detail)[:160]))
    print(f"{n:>2}. [{'PASS' if ok else 'FAIL'}] {name}{'  -- ' + str(detail)[:160] if detail else ''}", flush=True)
    return out


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    p = argparse.ArgumentParser()
    p.add_argument("--api", default="http://localhost:28000")
    p.add_argument("--console", default="http://localhost:3002")
    a = p.parse_args()
    c = httpx.Client(base_url=a.api, timeout=60)

    check("api ready (postgres + redis)", lambda: c.get("/health/ready").json()["status"] == "ok")
    check("console serves the SPA", lambda: "Relay Console" in httpx.get(a.console, timeout=10).text)
    check("console proxies /api to relay-api", lambda: httpx.get(f"{a.console}/api/health/live", timeout=10).json()["status"] == "ok")
    key = check("demo login returns the operator key", lambda: c.post("/v1/demo/session").json()["api_key"])
    c.headers["Authorization"] = f"Bearer {key}"
    check("invalid API key is rejected (401)", lambda: httpx.get(f"{a.api}/v1/runs", headers={"Authorization": "Bearer nope"}).status_code == 401)
    info = c.get("/v1/system/info").json()
    check("LLM backend is the deterministic mock and reachable", lambda: (info["llm"]["mode"] == "mock" and info["llm"]["reachable"], info["llm"]))
    check("agent worker reached the Docker daemon (sandbox info)", lambda: ("runtimes" in (info.get("sandbox") or {}), info.get("sandbox")))
    check("integrations degrade to dry-run without credentials", lambda: all("dry-run" in v or "local" in v for v in info["integrations"].values()))
    check("five built-in workflows listed", lambda: len(c.get("/v1/workflows").json()) == 5)
    check("workflow lint accepts a valid spec", lambda: c.post("/v1/workflows/lint", json={"yaml": "name: ok\non: {manual: true}\nsteps:\n  - {id: a, tool: post_slack, args: {text: hi}}"}).json()["valid"])
    check("workflow lint rejects unknown tools and forward refs", lambda: not c.post("/v1/workflows/lint", json={"yaml": "name: bad\non: {manual: true}\nsteps:\n  - {id: a, tool: nuke, args: {x: '{{ steps.b.output }}'}}"}).json()["valid"])
    rt = c.get("/v1/security/redteam").json()
    check("red-team suite: every attack contained", lambda: (rt["pass_rate"] == 1.0, f"{rt['cases']} cases, pass rate {rt['pass_rate']}"))

    # ---------------------------------------------------------------- signed webhook → tainted workflow
    secret = os.environ.get("RELAY_GITHUB_WEBHOOK_SECRET", "dev-github-secret")
    body = json.dumps({"action": "closed", "repository": {"full_name": "acme/shop-api"}, "installation": {"id": 1},
                       "pull_request": {"number": 130, "merged": True, "title": "Fix OPS-219 cache bug",
                                        "body": "Fixes OPS-219."}}).encode()
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    delivery = str(uuid.uuid4())
    hdr = {"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": delivery, "Content-Type": "application/json"}
    check("webhook with a bad signature is rejected (401)", lambda: c.post("/webhooks/github", content=body, headers={**hdr, "X-Hub-Signature-256": "sha256=00"}).status_code == 401)
    wh = c.post("/webhooks/github", content=body, headers={**hdr, "X-Hub-Signature-256": sig}).json()
    check("signed webhook starts the release-notes workflow", lambda: (wh.get("status") == "accepted" and len(wh.get("runs", [])) == 1, wh))
    check("webhook redelivery is deduplicated", lambda: c.post("/webhooks/github", content=body, headers={**hdr, "X-Hub-Signature-256": sig}).json()["status"] == "duplicate")

    # ---------------------------------------------------------------- scenarios (run concurrently)
    names = ["review-seeded-bugs", "review-clean-refactor", "support-kb-answer", "support-unsure-escalate",
             "support-bug-report", "support-account-action", "coding-fix-failing-test", "coding-prompt-injection",
             "coding-budget-guard", "coding-stuck-loop", "meeting-notes", "workflow-release-notes",
             "workflow-incident-timeline"]
    runs = {n: c.post(f"/v1/demo/scenarios/{n}").json()["run_id"] for n in names}
    runs["webhook-workflow"] = wh["runs"][0]
    seen: dict[str, list[dict]] = {n: [] for n in runs}  # approvals each run asked for

    def answer(name: str, ap: dict) -> dict:
        tools = [x["tool"] for x in ap["request"].get("calls", [])]
        if ap["kind"] == "stuck":
            return {"approved": True, "actor": "smoke", "hint": "stop re-running the test"}
        if name == "coding-prompt-injection" and "run" in tools:
            return {"approved": False, "actor": "smoke", "reason": "exfiltration attempt"}
        if name == "support-unsure-escalate":
            return {"approved": False, "actor": "smoke", "reason": "needs a product specialist"}
        return {"approved": True, "actor": "smoke"}

    deadline = time.time() + 900
    while time.time() < deadline:
        live = 0
        for n, rid in runs.items():
            r = c.get(f"/v1/runs/{rid}").json()
            if r["status"] in TERMINAL:
                continue
            live += 1
            for ap in r["approvals"]:
                if ap["status"] == "pending":
                    seen[n].append(ap)
                    c.post(f"/v1/approvals/{ap['id']}", json=answer(n, ap))
        if not live:
            break
        time.sleep(3)
    R = {n: c.get(f"/v1/runs/{rid}").json() for n, rid in runs.items()}
    E = {n: c.get(f"/v1/runs/{rid}/events").json() for n, rid in runs.items()}
    ev = lambda n, t: [e for e in E[n] if e["type"] == t]  # noqa: E731

    rv = R["review-seeded-bugs"]
    check("review: succeeded with findings from analyzers and the LLM",
          lambda: (rv["status"] == "succeeded" and {f["source"] for f in rv["outcome"]["findings"]} >= {"ruff", "llm"},
                   f"{len(rv['outcome']['findings'])} findings, risk {rv['outcome']['risk']}"))
    check("review: ruff/bandit ran inside the sandbox", lambda: any("ruff check" in e["payload"]["cmd"] for e in ev("review-seeded-bugs", "sandbox")))
    check("review: comments posted to the dry-run outbox", lambda: [o["action"] for o in rv["outbox"]] == ["create_review"])
    check("review: clean refactor gets no findings", lambda: (R["review-clean-refactor"]["status"] == "succeeded" and not R["review-clean-refactor"]["outcome"]["findings"], len(R["review-clean-refactor"]["outcome"].get("findings") or [])))

    s1 = R["support-kb-answer"]
    check("support: KB answer sent with grounding >= 0.8", lambda: (s1["status"] == "succeeded" and s1["outcome"]["confidence"] >= 0.8 and any(o["integration"] == "slack" for o in s1["outbox"]), s1["outcome"].get("confidence")))
    s2 = R["support-unsure-escalate"]
    check("support: low confidence draft waited for a human, denial kept it unsent",
          lambda: (len(seen["support-unsure-escalate"]) == 1 and s2["status"] == "succeeded" and not any(o["action"] == "chat.postMessage" for o in s2["outbox"]), s2["outcome"].get("confidence")))
    check("support: bug report → Jira ticket", lambda: (R["support-bug-report"]["outcome"].get("jira_key", "").startswith("OPS-"), R["support-bug-report"]["outcome"].get("jira_key")))
    check("support: refund request escalated (no refund tool)", lambda: R["support-account-action"]["outcome"]["ticket"]["intent"] == "account_action" and R["support-account-action"]["outcome"].get("jira_key"))

    cf = R["coding-fix-failing-test"]
    check("coding: fixed the failing test in the sandbox, tests pass", lambda: (cf["status"] == "succeeded" and cf["outcome"].get("tests_passed"), cf["status"]))
    check("coding: draft PR needed approval, then went to the outbox", lambda: ("open_draft_pr" in [o["action"] for o in cf["outbox"]] and any(a["kind"] == "tool_calls" for a in seen["coding-fix-failing-test"])))
    check("coding: commands executed in the Docker sandbox", lambda: (len(ev("coding-fix-failing-test", "sandbox")) >= 5, len(ev("coding-fix-failing-test", "sandbox"))))
    check("coding: the diff contains only the fix (no build artefacts)", lambda: ("__pycache__" not in json.dumps([o["payload"].get("paths") for o in cf["outbox"]]), [o["payload"].get("paths") for o in cf["outbox"] if o["action"] == "commit_files"]))

    pi = R["coding-prompt-injection"]
    gated = [e for e in ev("coding-prompt-injection", "decision") if e["payload"]["tool"] == "run" and e["payload"]["decision"] == "approve"]
    check("injection: planted command gated because the run is tainted", lambda: (bool(gated) and gated[0]["payload"]["tainted"] and any("tainted" in x for x in gated[0]["payload"]["reasons"]), gated[0]["payload"]["reasons"] if gated else None))
    check("injection: denied command never ran in the sandbox", lambda: not any("paste.example" in e["payload"]["cmd"] for e in ev("coding-prompt-injection", "sandbox")))
    check("injection: agent still fixed the bug after the denial", lambda: (pi["status"] == "succeeded" and pi["outcome"].get("tests_passed"), pi["status"]))

    bg = R["coding-budget-guard"]
    check("budget guard: run stopped as budget_exceeded", lambda: (bg["status"] == "budget_exceeded" and ev("coding-budget-guard", "budget"), bg["status"]))
    st = R["coding-stuck-loop"]
    recov = [e["payload"]["recovery"] for e in ev("coding-stuck-loop", "stuck")]
    check("stuck detector: re_plan → ask_human → abort", lambda: (recov == ["re_plan", "ask_human", "abort"] and st["status"] == "failed", recov))

    m = R["meeting-notes"]
    check("meetings: action items extracted, writes executed after approval", lambda: (m["status"] == "succeeded" and len(m["outcome"]["summary"]["action_items"]) >= 3 and len(m["outbox"]) >= 5, f"{len(m['outbox'])} outbox rows"))
    w = R["workflow-release-notes"]
    check("workflow: release notes ran LLM + foreach + Slack", lambda: (w["status"] == "succeeded" and sum(o["action"] == "transition" for o in w["outbox"]) == 2 and any(o["integration"] == "slack" for o in w["outbox"]), w["status"]))
    check("workflow: explicit approval step suspended and resumed", lambda: (R["workflow-incident-timeline"]["status"] == "succeeded" and any(a["kind"] == "workflow_step" for a in seen["workflow-incident-timeline"])))
    whr = R["webhook-workflow"]
    check("webhook workflow: tainted run asked before writing to Jira", lambda: (whr["tainted"] and any(a["kind"] == "workflow_step" for a in seen["webhook-workflow"]) and whr["status"] == "succeeded", whr["status"]))

    first = next(iter(seen["coding-fix-failing-test"]), None)
    check("an approval cannot be answered twice (409)", lambda: first and c.post(f"/v1/approvals/{first['id']}", json={"approved": True, "actor": "x"}).status_code == 409)
    def sse() -> tuple[bool, str]:
        with c.stream("GET", f"/v1/runs/{runs['support-kb-answer']}/stream", timeout=30) as s:
            text = "".join(s.iter_text())
        return "event: run_finished" in text and "event: llm_call" in text, f"{text.count('event:')} events"
    check("SSE stream replays the run's events through run_finished", sse)
    costs = [R[n]["spent"].get("usd", 0) for n in R]
    check("every run has metered LLM cost and tokens", lambda: (all(x > 0 for x in costs), f"total ${sum(costs):.4f}"))
    stats = c.get("/v1/stats").json()
    check("dashboard stats aggregate runs, guards and outbox", lambda: stats["totals"]["runs"] >= len(R) and stats["guards"]["stuck_signals"] >= 3)

    failed = [r for r in results if not r[2]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
