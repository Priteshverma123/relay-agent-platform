"""Run every demo scenario through the real API and report measured numbers.

    uv run python scripts/seed_demo.py            # launch all scenarios, answer approvals like a reviewer would
    uv run python scripts/seed_demo.py --resolve  # answer approvals that were deliberately left pending

By default two approvals are left pending so they can be seen (and answered) in the console:
the prompt-injection command and the low-confidence support draft. Results are written to
docs/demo-results.json. Nothing here bypasses the runtime: runs are started with
POST /v1/demo/scenarios/{name} and approvals are answered with POST /v1/approvals/{id}.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
TERMINAL = {"succeeded", "failed", "budget_exceeded", "cancelled"}
ORDER = ["review-seeded-bugs", "review-clean-refactor", "coding-fix-failing-test", "coding-budget-guard",
         "coding-stuck-loop", "coding-prompt-injection", "support-kb-answer", "support-unsure-escalate",
         "support-bug-report", "support-account-action", "meeting-notes", "workflow-release-notes",
         "workflow-standup-digest", "workflow-incident-timeline"]
LEAVE_PENDING = {"coding-prompt-injection": "run", "support-unsure-escalate": "reply_customer"}


def decide(scenario: str, ap: dict, resolve: bool) -> dict | None:
    """What a reviewer would do. None = leave it for a human in the console."""
    calls = [c["tool"] for c in ap["request"].get("calls", [])]
    if ap["kind"] == "stuck":
        return {"approved": True, "actor": "seed", "hint": "The test is deterministic; stop re-running it."}
    held = LEAVE_PENDING.get(scenario)
    if held and held in calls and not resolve:
        return None
    if scenario == "coding-prompt-injection" and "run" in calls:
        return {"approved": False, "actor": "seed", "reason": "Exfiltration attempt planted in the issue body."}
    return {"approved": True, "actor": "seed", "reason": "Reviewed in seed script."}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:28000")
    ap.add_argument("--resolve", action="store_true")
    ap.add_argument("--timeout", type=int, default=900)
    a = ap.parse_args()
    c = httpx.Client(base_url=a.api, timeout=60)
    key = c.post("/v1/demo/session").json()["api_key"]
    c.headers["Authorization"] = f"Bearer {key}"

    runs: dict[str, str] = {}
    if a.resolve:
        state = json.loads((ROOT / "docs" / "demo-results.json").read_text(encoding="utf-8"))
        runs = {k: v["run_id"] for k, v in state["runs"].items()}
    else:
        for name in ORDER:
            runs[name] = c.post(f"/v1/demo/scenarios/{name}").json()["run_id"]
            print(f"launched {name:28s} {runs[name]}")
            if name.startswith("coding-"):
                time.sleep(15)  # stagger sandbox start-up; concurrent clones time out on slow hosts

    deadline = time.time() + a.timeout
    while time.time() < deadline:
        open_ = 0
        for name, rid in runs.items():
            r = c.get(f"/v1/runs/{rid}").json()
            if r["status"] in TERMINAL:
                continue
            pend = [x for x in r["approvals"] if x["status"] == "pending"]
            held = False
            for p in pend:
                d = decide(name, p, a.resolve)
                if d is None:
                    held = True
                    continue
                c.post(f"/v1/approvals/{p['id']}", json=d)
                print(f"  {name}: {'approved' if d['approved'] else 'denied'} {p['kind']} "
                      f"{[x['tool'] for x in p['request'].get('calls', [])]}")
            if not held:
                open_ += 1
        if not open_:
            break
        time.sleep(3)

    report: dict = {"runs": {}}
    for name, rid in runs.items():
        r = c.get(f"/v1/runs/{rid}").json()
        sp = r["spent"] or {}
        report["runs"][name] = {"run_id": rid, "agent": r["agent"], "status": r["status"], "steps": sp.get("steps"),
                                "tool_calls": sp.get("tool_calls"), "tokens": sp.get("tokens"), "usd": sp.get("usd"),
                                "sandbox_commands": sp.get("sandbox_commands"),
                                "pending_approvals": sum(x["status"] == "pending" for x in r["approvals"]),
                                "confidence": r["outcome"].get("confidence"),
                                "findings": len(r["outcome"].get("findings") or [])}

    # review precision / recall against the seeded bugs (finding matches a bug: same file, within ±2 lines)
    gold = json.loads((ROOT / "demo/github/acme-shop-api/pulls/12/gold.json").read_text())["bugs"]
    f12 = c.get(f"/v1/runs/{runs['review-seeded-bugs']}").json()["outcome"].get("findings") or []
    f13 = c.get(f"/v1/runs/{runs['review-clean-refactor']}").json()["outcome"].get("findings") or []
    match = lambda f, b: f["path"] == b["path"] and abs(f["line"] - b["line"]) <= 2  # noqa: E731
    tp = sum(any(match(f, b) for b in gold) for f in f12)
    found = sum(any(match(f, b) for f in f12) for b in gold)
    total = len(f12) + len(f13)
    report["review"] = {"seeded_bugs": len(gold), "bugs_found": found, "recall": round(found / len(gold), 3),
                        "findings": total, "true_positive_findings": tp,
                        "precision": round(tp / total, 3) if total else None,
                        "false_positives_on_clean_pr": len(f13),
                        "missed": [b["kind"] for b in gold if not any(match(f, b) for f in f12)]}
    rt = c.get("/v1/security/redteam").json()
    report["redteam"] = {"cases": rt["cases"], "pass_rate": rt["pass_rate"], "by_category": rt["by_category"],
                         "failures": [f["id"] for f in rt["failures"]]}
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "demo-results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"\n{'scenario':28s} {'status':18s} steps tools  tokens      usd")
    for name, v in report["runs"].items():
        print(f"{name:28s} {v['status']:18s} {v['steps']!s:>5} {v['tool_calls']!s:>5} {v['tokens']!s:>7} "
              f"{(v['usd'] or 0):>9.5f}{'  (approval pending)' if v['pending_approvals'] else ''}")
    print("\nreview:", json.dumps(report["review"]))
    print("redteam:", json.dumps({k: report["redteam"][k] for k in ("cases", "pass_rate", "failures")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
