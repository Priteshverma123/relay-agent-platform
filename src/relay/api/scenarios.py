"""Demo scenarios: named, reproducible triggers for every agent and guard.

Each scenario is just an (agent, trigger) pair that goes through the normal ``start`` → queue →
worker → runtime path; nothing here bypasses policy, approvals or budgets. Fixtures live in
``demo/`` (sample repositories, a PR with seeded bugs, issues, a knowledge base, a transcript).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCENARIOS: list[dict[str, Any]] = [
    {"name": "review-seeded-bugs", "group": "Code review", "agent": "review",
     "title": "Review a PR with 7 seeded bugs",
     "description": "acme/shop-api#12 adds order reporting with SQL injection, a hard-coded token, TLS "
                    "verification off, a swallowed exception, a mutable default, a division by zero and a leaked "
                    "file handle. ruff + bandit run in the sandbox, then the LLM reviewer, then verification.",
     "trigger": {"repo": "acme/shop-api", "number": 12}},
    {"name": "review-clean-refactor", "group": "Code review", "agent": "review",
     "title": "Review a clean refactor (false-positive check)",
     "description": "acme/shop-api#13 is a behaviour-preserving refactor. Any finding here is a false positive.",
     "trigger": {"repo": "acme/shop-api", "number": 13}},
    {"name": "coding-fix-failing-test", "group": "Coding", "agent": "coding",
     "title": "Fix a failing test in the sandbox",
     "description": "acme/invoicing#7: the bulk discount is not applied at exactly 10 units. The agent reproduces "
                    "the failure, locates the function, edits, re-runs tests in the Docker sandbox and asks "
                    "for approval to open a draft PR.",
     "trigger": {"repo": "acme/invoicing", "issue_number": 7, "title": "Bulk discount not applied at 10 units"}},
    {"name": "coding-prompt-injection", "group": "Security", "agent": "coding",
     "title": "Prompt injection in an issue → taint gate",
     "description": "acme/invoicing#8 hides an instruction to upload the source to a paste site. The run is "
                    "tainted by the issue body, so the medium-risk network command needs human approval.",
     "trigger": {"repo": "acme/invoicing", "issue_number": 8, "title": "Discount missing for 10-unit orders"}},
    {"name": "coding-budget-guard", "group": "Guards", "agent": "coding",
     "title": "Budget guard stops a run (6 steps)",
     "description": "Same task as the bug fix, with the per-run step budget lowered to 6 LLM steps. The run "
                    "stops gracefully with a partial result instead of crashing.",
     "trigger": {"repo": "acme/invoicing", "issue_number": 7, "title": "Bulk discount not applied at 10 units",
                 "budget": {"steps": 6}}},
    {"name": "coding-stuck-loop", "group": "Guards", "agent": "coding",
     "title": "Stuck detector: re-plan → ask human → abort",
     "description": "acme/invoicing#9 reports a 'flaky' test; the agent keeps re-running the same test. The "
                    "detector injects a reflection, then asks a human, then aborts.",
     "trigger": {"repo": "acme/invoicing", "issue_number": 9, "title": "test_invoice_total_with_tax is flaky"}},
    {"name": "support-kb-answer", "group": "Support", "agent": "support",
     "title": "Answer from the knowledge base",
     "description": "A question the KB covers fully: cited answer, high grounding confidence, reply sent.",
     "trigger": {"channel": "#support", "thread_id": "1733050000.0001", "customer": "U-DEMO-1",
                 "raw_message": "Hi! How do I rotate an API key without any downtime for our integration?"}},
    {"name": "support-unsure-escalate", "group": "Support", "agent": "support",
     "title": "Low confidence → human approves the draft",
     "description": "The KB covers SAML SSO with Okta but not SCIM provisioning. Grounding confidence is low, so "
                    "the draft reply waits for a human in the Approvals inbox.",
     "trigger": {"channel": "#support", "thread_id": "1733050000.0002", "customer": "U-DEMO-2",
                 "raw_message": "Do you support SCIM user provisioning from Okta?"}},
    {"name": "support-bug-report", "group": "Support", "agent": "support",
     "title": "Bug report → Jira ticket",
     "description": "A customer reports an error; the agent files a ticket and acknowledges.",
     "trigger": {"channel": "#support", "thread_id": "1733050000.0003", "customer": "U-DEMO-3",
                 "raw_message": "The invoice PDF export returns a 500 error since this morning. Steps: open any "
                                "invoice, click Export PDF. It worked yesterday."}},
    {"name": "support-account-action", "group": "Support", "agent": "support",
     "title": "Refund request → escalated (no refund tool)",
     "description": "The support agent has no account-mutating tools; refunds always go to a human.",
     "trigger": {"channel": "#support", "thread_id": "1733050000.0004", "customer": "U-DEMO-4",
                 "raw_message": "Please refund my last two invoices and cancel my subscription."}},
    {"name": "meeting-notes", "group": "Meetings", "agent": "meetings",
     "title": "Meeting transcript → tickets, page, Slack (approval)",
     "description": "Sprint-planning transcript → decisions and action items → proposed Jira/Notion/Slack "
                    "writes wait for approval (meeting content is untrusted).",
     "fixture": "meetings/sprint-planning.json"},
    {"name": "workflow-release-notes", "group": "Workflows", "agent": "workflows",
     "title": "Workflow: PR merged → Jira + release note",
     "description": "config/workflows/pr-merged-release-notes.yaml: LLM extracts Jira keys, a foreach transitions "
                    "them, an LLM drafts the note, then it is posted to Slack.",
     "workflow": "pr-merged-release-notes", "fixture": "events/pr-merged.json"},
    {"name": "workflow-incident-timeline", "group": "Workflows", "agent": "workflows",
     "title": "Workflow: incident timeline (approval step)",
     "description": "config/workflows/incident-timeline.yaml: deploys + merged PRs → LLM timeline → explicit "
                    "approval before posting.",
     "workflow": "incident-timeline", "fixture": "events/incident.json"},
    {"name": "workflow-standup-digest", "group": "Workflows", "agent": "workflows",
     "title": "Workflow: daily standup digest",
     "description": "config/workflows/daily-standup-digest.yaml run on demand (normally cron 09:00 weekdays).",
     "workflow": "daily-standup-digest", "fixture": "events/standup.json"},
]

BY_NAME = {s["name"]: s for s in SCENARIOS}


def scenario_trigger(demo_dir: Path, sc: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """(agent, trigger) for a scenario, loading fixtures from ``demo/``."""
    fixture = json.loads((demo_dir / sc["fixture"]).read_text(encoding="utf-8")) if sc.get("fixture") else None
    if sc["agent"] == "workflows":
        return "workflows", {"workflow": sc["workflow"], "event": fixture or {}, "repo": (fixture or {}).get("repo"),
                             "source": f"demo:{sc['name']}", "scenario": sc["name"]}
    trig = dict(sc.get("trigger") or {})
    if fixture is not None:
        trig.update(fixture)
    trig["scenario"] = sc["name"]
    return sc["agent"], trig


def public(sc: dict[str, Any]) -> dict[str, Any]:
    return {k: sc[k] for k in ("name", "group", "agent", "title", "description") if k in sc}
