"""Local and dry-run integrations, used when no real credentials are configured.

* ``LocalGitHub`` serves repositories, issues and pull requests from ``demo/github`` fixtures
  (the same shapes the GitHub REST API returns) and materialises sample repositories into the
  sandbox with ``git init``. Every write (review, commit, draft PR, comment) goes to the outbox.
* ``DryRunSlack`` / ``DryRunJira`` / ``DryRunNotion`` record what would have been sent.

The agents, policy engine, approvals and idempotency layer are exactly the same code paths as with
real clients: only the last hop (the HTTP call to the vendor) is replaced by an outbox row and an
``external_effect`` event, so the console can show precisely what Relay would have done.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from relay.common.logging import redact
from relay.core.events import Event, EventSink, EventType
from relay.db.models import OutboxMessage
from relay.db.session import tenant_session


def _no_nul(v: Any) -> Any:
    """Postgres JSONB rejects NUL characters; binary content is never meaningful in the outbox."""
    if isinstance(v, str):
        return v.replace("\x00", "")
    if isinstance(v, dict):
        return {k: _no_nul(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_no_nul(x) for x in v]
    return v


class OutboxSink:
    """Persists external side effects (outbox table) and mirrors them into the run's event log."""

    def __init__(self, tenant_id: str, run_id: uuid.UUID | None, events: EventSink | None = None,
                 *, dry_run: bool = True) -> None:
        self.tenant_id, self.run_id, self.events, self.dry_run = tenant_id, run_id, events, dry_run

    async def record(self, integration: str, action: str, target: str, payload: dict[str, Any]) -> None:
        clean = _no_nul(redact(payload))
        async with tenant_session(self.tenant_id) as s:
            s.add(OutboxMessage(tenant_id=uuid.UUID(self.tenant_id), run_id=self.run_id, integration=integration,
                                action=action, target=target[:300], payload=clean, dry_run=self.dry_run))
        if self.events is not None and self.run_id is not None:
            preview = {k: (v[:400] if isinstance(v, str) else v) for k, v in clean.items()
                       if k not in ("files", "comments", "lines")}
            await self.events.append(self.run_id, Event(EventType.EXTERNAL, {
                "integration": integration, "action": action, "target": target, "dry_run": self.dry_run,
                "preview": preview}))

    async def count(self, integration: str, action: str) -> int:
        async with tenant_session(self.tenant_id) as s:
            return int((await s.execute(select(func.count()).select_from(OutboxMessage).where(
                OutboxMessage.integration == integration, OutboxMessage.action == action))).scalar_one())


# --------------------------------------------------------------------------- GitHub (fixtures)
def _key(repo: str) -> str:
    return repo.replace("/", "-")


def _read_tree(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in sorted(root.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts}


def unified_diff(base: dict[str, str], head: dict[str, str]) -> str:
    """git-style unified diff between two {path: text} trees."""
    out: list[str] = []
    for path in sorted(set(base) | set(head)):
        a, b = base.get(path), head.get(path)
        if a == b:
            continue
        out.append(f"diff --git a/{path} b/{path}")
        if a is None:
            out.append("new file mode 100644")
        elif b is None:
            out.append("deleted file mode 100644")
        lines = difflib.unified_diff((a or "").splitlines(), (b or "").splitlines(),
                                     fromfile="/dev/null" if a is None else f"a/{path}",
                                     tofile="/dev/null" if b is None else f"b/{path}", lineterm="", n=3)
        out.extend(lines)
    return "\n".join(out) + "\n"


class LocalGitHub:
    """Drop-in for ``GitHubApp`` backed by ``demo/github`` (reads) and the outbox (writes)."""

    live = False

    def __init__(self, demo_dir: Path, sink: OutboxSink) -> None:
        self.root = demo_dir / "github"
        self.repos = demo_dir / "repos"
        self.sink = sink

    def _json(self, *parts: str) -> Any:
        p = self.root.joinpath(*parts)
        if not p.exists():
            raise FileNotFoundError(f"demo fixture not found: {p.relative_to(self.root.parent)}")
        return json.loads(p.read_text(encoding="utf-8"))

    # ------------------------------------------------------------------ reads
    async def get_issue(self, inst: int, repo: str, number: int) -> dict[str, Any]:
        return self._json(_key(repo), "issues", f"{number}.json")  # type: ignore[no-any-return]

    async def get_pr(self, inst: int, repo: str, number: int) -> dict[str, Any]:
        return self._json(_key(repo), "pulls", str(number), "pr.json")  # type: ignore[no-any-return]

    def _pr_trees(self, repo: str, number: int) -> tuple[dict[str, str], dict[str, str]]:
        d = self.root / _key(repo) / "pulls" / str(number)
        return _read_tree(d / "base"), _read_tree(d / "head")

    async def get_pr_diff(self, inst: int, repo: str, number: int) -> str:
        base, head = self._pr_trees(repo, number)
        return unified_diff(base, head)

    async def get_file(self, inst: int, repo: str, path: str, ref: str) -> str:
        for d in sorted((self.root / _key(repo) / "pulls").glob("*")):
            pr = json.loads((d / "pr.json").read_text(encoding="utf-8"))
            if pr["head"]["sha"] == ref and (d / "head" / path).exists():
                return (d / "head" / path).read_text(encoding="utf-8")
        raise FileNotFoundError(path)

    async def list_review_comments(self, inst: int, repo: str, number: int) -> list[dict[str, Any]]:
        return []

    async def search_prs(self, inst: int, repo: str, query: str) -> list[dict[str, Any]]:
        try:
            return self._json(_key(repo), "merged_prs.json")  # type: ignore[no-any-return]
        except FileNotFoundError:
            return []

    async def recent_deploys(self, inst: int, repo: str) -> list[dict[str, Any]]:
        try:
            return self._json(_key(repo), "deployments.json")  # type: ignore[no-any-return]
        except FileNotFoundError:
            return []

    async def checkout(self, sandbox: Any, inst: int, repo: str, branch: str) -> str:
        """Materialise ``demo/repos/<owner>-<name>`` in the sandbox as a fresh git repository."""
        files = _read_tree(self.repos / _key(repo))
        if not files:
            raise FileNotFoundError(f"no demo repository for {repo}")
        for path, text in files.items():
            await sandbox.write_file(path, text)
        r = await sandbox.exec(
            f"git init -q -b {branch} && git add -A && git -c user.name=relay -c user.email=relay@localhost "
            f"commit -q -m 'import {repo}' && git rev-parse HEAD", timeout_s=120)
        if r.exit_code != 0:
            raise RuntimeError(f"checkout failed: {r.output[-400:]}")
        return r.output.strip().splitlines()[-1]

    # ------------------------------------------------------------------ writes (outbox)
    async def create_review(self, inst: int, repo: str, number: int, commit_sha: str, body: str,
                            comments: list[dict[str, Any]], event: str = "COMMENT") -> dict[str, Any]:
        n = await self.sink.count("github", "create_review") + 1
        await self.sink.record("github", "create_review", f"{repo}#{number}", {
            "event": event, "commit_id": commit_sha, "body": body, "comments": comments,
            "comment_count": len(comments)})
        return {"id": n, "dry_run": True}

    async def comment_issue(self, inst: int, repo: str, number: int, body: str) -> dict[str, Any]:
        await self.sink.record("github", "comment_issue", f"{repo}#{number}", {"body": body})
        return {"id": 0, "dry_run": True}

    async def commit_files(self, inst: int, repo: str, branch: str, base_sha: str, files: dict[str, str | None],
                           message: str) -> str:
        sha = hashlib.sha1(json.dumps([branch, base_sha, files, message], sort_keys=True).encode()).hexdigest()
        await self.sink.record("github", "commit_files", f"{repo}@{branch}", {
            "message": message, "base_sha": base_sha, "sha": sha, "files": files, "paths": sorted(files)})
        return sha

    async def open_draft_pr(self, inst: int, repo: str, head: str, base: str, title: str, body: str) -> dict[str, Any]:
        n = await self.sink.count("github", "open_draft_pr") + 1
        url = f"dry-run://github/{repo}/pull/{head}"
        await self.sink.record("github", "open_draft_pr", f"{repo}:{head}→{base}", {
            "title": title, "body": body, "head": head, "base": base, "draft": True, "url": url})
        return {"html_url": url, "number": n, "draft": True, "dry_run": True}

    async def aclose(self) -> None:
        return None


# --------------------------------------------------------------------------- Slack / Jira / Notion
class DryRunSlack:
    live = False

    def __init__(self, sink: OutboxSink) -> None:
        self.sink = sink

    async def post(self, channel: str, text: str, thread_ts: str | None = None) -> dict[str, Any]:
        await self.sink.record("slack", "chat.postMessage", channel or "#unknown",
                               {"text": text, "thread_ts": thread_ts})
        return {"ok": True, "channel": channel, "ts": "dry-run", "dry_run": True}

    async def request_approval(self, channel: str, approval_id: str, run_id: str, agent: str,
                               request: dict[str, Any]) -> dict[str, Any]:
        calls = [{"tool": c.get("tool"), "risk": c.get("risk"), "reasons": c.get("reasons", [])[:3]}
                 for c in request.get("calls", [])[:5]]
        await self.sink.record("slack", "approval_request", channel, {
            "approval_id": approval_id, "agent": agent, "kind": request.get("kind"), "calls": calls,
            "text": f"{agent} run {run_id[:8]} needs approval ({request.get('kind')}). "
                    "Answer it in the Relay console (Approvals) or with POST /v1/approvals/{id}."})
        return {"ok": True, "dry_run": True}

    async def aclose(self) -> None:
        return None


class DryRunJira:
    live = False

    def __init__(self, sink: OutboxSink, project: str, demo_dir: Path) -> None:
        self.sink, self.project, self.demo_dir = sink, project, demo_dir

    async def create_issue(self, summary: str, description: str, issue_type: str = "Task",
                           labels: list[str] | None = None, assignee_account_id: str | None = None) -> dict[str, Any]:
        n = await self.sink.count("jira", "create_issue") + 101
        key = f"{self.project}-{n}"
        await self.sink.record("jira", "create_issue", key, {"summary": summary, "description": description,
                                                             "issue_type": issue_type, "labels": labels or []})
        return {"key": key, "dry_run": True}

    async def transition(self, key: str, to_status: str) -> None:
        await self.sink.record("jira", "transition", key, {"to": to_status})

    async def search(self, jql: str) -> list[dict[str, Any]]:
        p = self.demo_dir / "jira" / "issues.json"
        issues = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
        if "blocked" in jql.lower():
            issues = [i for i in issues if i.get("status", "").lower() == "blocked"]
        return issues  # type: ignore[no-any-return]

    async def aclose(self) -> None:
        return None


class DryRunNotion:
    live = False

    def __init__(self, sink: OutboxSink) -> None:
        self.sink = sink

    async def create_page(self, parent_page_id: str | None, title: str, markdown_lines: list[str]) -> dict[str, Any]:
        await self.sink.record("notion", "create_page", title, {"parent": parent_page_id, "title": title,
                                                                "lines": markdown_lines[:90]})
        return {"id": "dry-run", "url": f"dry-run://notion/{title[:60]}", "dry_run": True}

    async def aclose(self) -> None:
        return None
