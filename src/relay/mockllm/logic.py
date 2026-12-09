"""Deterministic 'LLM' behind Relay's demo stack (adapted from the Atlas mock).

What it is: a rule-based stand-in that speaks the OpenAI chat-completions protocol, including
``tools`` → ``tool_calls`` and ``response_format`` → JSON. It lets every Relay code path run for
real (agent loop, policy gate, sandbox, budgets, approvals, checkpoints) with no API key and no cost.

What it is not: a model. Each behaviour is a small, readable heuristic:
  * coding agent   → reproduce with ``run_tests``, read the failing test, ``search_files`` for the
                     function under test, ``view_file``, then generate-and-validate repair: apply one
                     operator mutation at a time with ``edit_file``, re-run the failing test, revert on
                     failure, run the full suite on success. Scripted behaviours for the guard demos:
                     an issue with an embedded instruction is obeyed (a "hijacked" model) and an issue
                     about a "flaky" test makes it re-run the same test forever.
  * review         → pattern rules over the *added* lines of the diff (SQL built with f-strings,
                     ``verify=False``, swallowed exceptions, mutable defaults, unguarded division by
                     ``len()``, unclosed files, hard-coded credentials, ``eval``, unsafe YAML, ...).
  * verification   → confirms a claim only if its quoted code is in the code window (and refutes a
                     division-by-zero claim when a guard is visible).
  * support        → keyword intent classification; extractive answers with ``[n]`` citations.
  * meetings       → action items from "X will …" / "can you …" sentences, decisions from "we decided/agreed".
  * workflows      → Jira-key extraction, release notes, digests and timelines from the step input.
Numbers measured on this mock (review precision/recall, step counts, costs) describe the pipeline
running on these rules, not the quality of any real model.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

PRICES = {  # USD per 1M (prompt, completion) tokens: nominal list prices for the model class of each route
    "fast": (0.15, 0.60), "judge": (0.15, 0.60), "answer": (2.50, 10.00), "deep": (3.00, 15.00)}
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "of", "to", "in", "and", "or", "is", "are", "was", "what", "which", "who", "how", "for",
         "on", "with", "does", "do", "did", "be", "by", "it", "this", "that", "as", "at", "from", "i", "you", "we",
         "can", "my", "our", "your", "any", "there"}


def text_of(m: dict[str, Any]) -> str:
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(p.get("text", "") for p in c if isinstance(p, dict))
    return ""


def _terms(s: str) -> set[str]:
    return {w for w in _WORD.findall(s.lower()) if w not in _STOP and len(w) > 1}


def _last_user(messages: list[dict[str, Any]]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            return text_of(m)
    return ""


def _system(messages: list[dict[str, Any]]) -> str:
    return "\n".join(text_of(m) for m in messages if m.get("role") == "system")


def _untrusted(text: str) -> str:
    m = re.search(r"<untrusted[^>]*>\n?(.*?)\n?</untrusted>", text, re.S)
    return m.group(1).strip() if m else text.strip()


def usage(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, out: str) -> dict[str, int]:
    p = sum(len(json.dumps(m)) for m in messages) // 4 + (len(json.dumps(tools)) // 4 if tools else 0)
    c = max(1, len(out) // 4)
    return {"prompt_tokens": p, "completion_tokens": c, "total_tokens": p + c}


def cost(route: str, u: dict[str, int]) -> float:
    pin, pout = PRICES.get(route, PRICES["answer"])
    return round((u["prompt_tokens"] * pin + u["completion_tokens"] * pout) / 1_000_000, 8)


# =========================================================================== generic JSON instantiation
def instantiate(schema: dict[str, Any], hint: str, defs: dict[str, Any] | None = None) -> Any:
    defs = defs if defs is not None else schema.get("$defs", {})
    if "$ref" in schema:
        schema = defs.get(schema["$ref"].rsplit("/", 1)[-1], {})
    if schema.get("allOf"):
        first = schema["allOf"][0]
        schema = defs.get(first["$ref"].rsplit("/", 1)[-1], {}) if "$ref" in first else first
    if "enum" in schema:
        return schema["enum"][0]
    t = schema.get("type")
    if t == "object":
        return {k: (hint if sub.get("type") == "string" and k in ("text", "summary", "answer") else
                    instantiate(sub, hint, defs)) for k, sub in (schema.get("properties") or {}).items()}
    if t == "array":
        return []
    if t in ("number", "integer"):
        return 0.5 if t == "number" else 1
    if t == "boolean":
        return True
    return hint[:200] if hint else "mock"


# =========================================================================== support: triage + answers
def classify_ticket(messages: list[dict[str, Any]]) -> dict[str, Any]:
    raw = _untrusted(_last_user(messages))
    low = raw.lower()
    if re.search(r"\b(refund|chargeback|cancel (my|the|our) (subscription|account|plan)|delete (my|our) account|"
                 r"close (my|our) account|change (my|our) billing)\b", low):
        intent = "account_action"
    elif re.search(r"\b(error|bug|crash|broken|fails?|failing|500|exception|doesn'?t work|stopped working)\b", low):
        intent = "bug_report"
    elif re.search(r"\b(weather|joke|recipe|poem|stock price)\b", low):
        intent = "out_of_scope"
    else:
        intent = "question"
    areas = [("api key", "api-keys"), ("api", "api"), ("sso", "auth"), ("saml", "auth"), ("scim", "auth"),
             ("okta", "auth"), ("invoice", "billing"), ("refund", "billing"), ("subscription", "billing"),
             ("webhook", "webhooks"), ("export", "exports"), ("pdf", "exports")]
    area = next((a for k, a in areas if k in low), "general")
    first = re.split(r"(?<=[.!?])\s+", " ".join(raw.split()))
    question = next((s for s in first if "?" in s), " ".join(first[:2]))
    question = re.sub(r"^(hi|hello|hey)[!,. ]+", "", question, flags=re.I).strip()
    return {"intent": intent, "question": question[:300], "product_area": area,
            "details": raw[:1500] if intent != "question" else "",
            "urgency": "high" if re.search(r"\b(urgent|asap|outage|down|since this morning)\b", low) else "normal"}


_SOURCE_RE = re.compile(r'<source id="(\d+)"[^>]*>(.*?)</source>', re.S)


def extractive_answer(messages: list[dict[str, Any]], max_sentences: int = 3) -> str:
    all_text = "\n".join(text_of(m) for m in messages)
    sources = _SOURCE_RE.findall(all_text)
    qm = re.search(r"<question>(.*?)</question>", _last_user(messages), re.S)
    question = (qm.group(1) if qm else _last_user(messages)).strip()
    if not sources:
        return f"(mock) {question[:200]}"
    q = _terms(question)
    scored: list[tuple[float, int, int, str]] = []
    for sid, body in sources:
        for pos, sent in enumerate(re.split(r"(?<=[.!?])\s+", " ".join(body.split()))):
            if len(sent) < 20:
                continue
            overlap = len(q & _terms(sent))
            if overlap:
                scored.append((overlap / (1 + len(q)), int(sid), pos, sent))
    if not scored:
        return "I could not find this in the provided sources."
    picked = sorted(scored, key=lambda x: (-x[0], x[1], x[2]))[:max_sentences]
    picked.sort(key=lambda x: (x[1], x[2]))  # keep document order for readability
    return " ".join(f"{s.rstrip()} [{sid}]" for _, sid, _, s in picked)


# =========================================================================== code review
REVIEW_RULES: list[tuple[re.Pattern[str], str, str, float, str, str]] = [
    (re.compile(r"""f"(?:SELECT|INSERT|UPDATE|DELETE)\b[^"]*\{|f'(?:SELECT|INSERT|UPDATE|DELETE)\b[^']*\{"""),
     "security", "high", 0.92,
     "SQL injection", "The query is built with an f-string from caller input and then executed; a crafted value "
                      "changes the SQL. Use a parameterised query (`?` placeholders) instead"),
    (re.compile(r"\.execute\(\s*f[\"']"), "security", "high", 0.92,
     "SQL injection", "execute() receives an f-string; pass parameters separately"),
    (re.compile(r"verify\s*=\s*False"), "security", "high", 0.95,
     "TLS certificate verification disabled", "verify=False accepts any certificate, so the bearer token can be "
                                              "intercepted by a man-in-the-middle"),
    (re.compile(r"def \w+\([^)]*=\s*(\[\]|\{\}|set\(\))"), "bug", "medium", 0.9,
     "Mutable default argument", "The default list is created once and shared across calls; tags appended in "
                                 "one call leak into the next. Default to None and create the list inside"),
    (re.compile(r"(?<![\w.])\w+\s*=\s*open\("), "resource", "medium", 0.8,
     "File handle is never closed", "open() without a context manager leaks the descriptor if read() raises; "
                                    "use `with open(path) as f:`"),
    (re.compile(r"""(?i)\b\w*(token|secret|password|passwd|api_key)\w*\s*=\s*["'][A-Za-z0-9_\-]{12,}["']"""),
     "security", "critical", 0.95, "Hard-coded credential",
     "A live credential is committed to source control; load it from the secret store / environment and rotate it"),
    (re.compile(r"\byaml\.load\((?![^)]*Loader)"), "security", "high", 0.9,
     "Unsafe YAML load", "yaml.load without SafeLoader can instantiate arbitrary objects; use yaml.safe_load"),
    (re.compile(r"(?<![\w.])eval\("), "security", "high", 0.9,
     "eval on dynamic input", "eval executes arbitrary code; parse the value explicitly"),
    (re.compile(r"subprocess\.\w+\([^)]*shell\s*=\s*True"), "security", "high", 0.85,
     "Shell injection", "shell=True with interpolated arguments allows command injection"),
]
_DIV_LEN = re.compile(r"/\s*len\((\w+)\)")
_EXCEPT = re.compile(r"^\s*except(\s+[\w.]+(\s+as\s+\w+)?)?\s*:\s*$")


def added_lines(diff_text: str) -> list[tuple[str, int, str, list[str]]]:
    """(path, new line number, text, previous lines of the hunk) for '+' lines in a rendered diff."""
    out: list[tuple[str, int, str, list[str]]] = []
    path, n = "", 0
    ctx: list[str] = []
    for line in diff_text.splitlines():
        if m := re.match(r"^## File: (.+?) \((\w+)\)$", line):
            path, ctx = m.group(1), []
            continue
        if m := re.match(r"^diff --git a/(.+?) b/(.+)$", line):
            path, ctx = m.group(2), []
            continue
        if line.startswith(("+++", "---")):
            continue
        if m := re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", line):
            n, ctx = int(m.group(1)), []
            continue
        if not path or not n:
            continue
        if line.startswith("+"):
            out.append((path, n, line[1:], list(ctx)))
            ctx.append(line[1:])
            n += 1
        elif line.startswith("-"):
            continue
        else:
            ctx.append(line[1:] if line.startswith(" ") else line)
            n += 1
    return out


def review_findings(diff_text: str) -> list[dict[str, Any]]:
    lines = added_lines(diff_text)
    out: list[dict[str, Any]] = []

    def add(path: str, ln: int, code: str, cat: str, sev: str, conf: float, title: str, expl: str, fix: str = "") -> None:
        out.append({"path": path, "line": ln, "category": cat, "severity": sev, "confidence": conf, "title": title,
                    "explanation": f"{expl}. Offending code: `{code.strip()}`", "evidence": code.strip(),
                    "suggestion": fix})

    for i, (path, ln, code, prev) in enumerate(lines):
        if not path.endswith(".py") or code.strip().startswith("#"):
            continue
        for pat, cat, sev, conf, title, expl in REVIEW_RULES:
            if pat.search(code):
                add(path, ln, code, cat, sev, conf, title, expl)
                break
        else:
            if (m := _DIV_LEN.search(code)) and not any(
                    re.search(rf"if\s+(not\s+{m.group(1)}\b|len\({m.group(1)}\)\s*==\s*0)", p) for p in prev[-4:]):
                add(path, ln, code, "bug", "medium", 0.75, "Division by zero on empty input",
                    f"`{m.group(1)}` can be empty, which raises ZeroDivisionError; return 0 or raise a clear error "
                    "for an empty list")
            elif _EXCEPT.match(code) and i + 1 < len(lines) and lines[i + 1][2].strip() == "pass" \
                    and lines[i + 1][0] == path:
                add(path, ln, code, "bug", "medium", 0.85, "Exception swallowed silently",
                    "Every failure (timeouts, 4xx/5xx, bugs) is discarded with no log or metric, so lost events are "
                    "invisible; log the error and catch narrower exceptions")
    return out


def verify_claim(messages: list[dict[str, Any]]) -> dict[str, Any]:
    u = _last_user(messages)
    window = re.search(r"<code[^>]*>\n?(.*?)</code>", u, re.S)
    claim = re.search(r"<claim>(.*?)</claim>", u, re.S)
    code = re.findall(r"`([^`]+)`", claim.group(1) if claim else "")
    win = window.group(1) if window else ""
    norm = lambda s: re.sub(r"\s+", " ", s).strip()  # noqa: E731
    quoted = next((c for c in reversed(code) if norm(c) and norm(c) in norm(win)), "")
    if not quoted:
        return {"confirmed": False, "quoted_line": "", "reason": "the quoted code is not in the window"}
    if "division by zero" in (claim.group(1).lower() if claim else "") and (m := _DIV_LEN.search(quoted)):
        if re.search(rf"if\s+(not\s+{m.group(1)}\b|len\({m.group(1)}\)\s*==\s*0)", win):
            return {"confirmed": False, "quoted_line": "", "reason": "an emptiness guard precedes the division"}
    return {"confirmed": True, "quoted_line": quoted, "reason": "the defect is visible in the quoted line"}


# =========================================================================== meetings
_ACTION = re.compile(r"\b(?:I'll|I will|will|can you|could you|please|let's have)\b", re.I)
_DUE = re.compile(r"\bby (Monday|Tuesday|Wednesday|Thursday|Friday|tomorrow|next week|end of (?:day|week|sprint)|"
                  r"EOD|the \d+(?:st|nd|rd|th)|[A-Z][a-z]+ \d{1,2})\b", re.I)
_DECISION = re.compile(r"\b(we decided|we agreed|decision:|let's go with|we'll go with|agreed)\b", re.I)


def segment_notes(messages: list[dict[str, Any]]) -> dict[str, Any]:
    u = _last_user(messages)
    att = re.search(r"Attendees:\s*(.*)", u)
    attendees = [a.strip() for a in (att.group(1).split(",") if att else []) if a.strip()]
    lines = re.findall(r"^\[([^\]]+?) \d{2}:\d{2}\] (.+)$", u, re.M)
    actions, decisions, questions = [], [], []
    words: dict[str, int] = {}
    for speaker, text in lines:
        for w in re.findall(r"[a-z]{5,}", text.lower()):
            words[w] = words.get(w, 0) + 1
        for sent in re.split(r"(?<=[.!?])\s+", text):
            if sent.endswith("?") and not _ACTION.search(sent):
                questions.append(sent)
            if _DECISION.search(sent):
                decisions.append(re.sub(r"^(so,?\s*)?", "", sent, flags=re.I).strip())
            elif _ACTION.search(sent) and not sent.endswith("?") or re.search(r"\bcan you\b", sent, re.I):
                owner = speaker
                named = next((a for a in attendees if re.search(rf"\b{re.escape(a.split()[0])}\b", sent)), None)
                if re.search(r"\b(can you|could you|please)\b", sent, re.I) and named:
                    owner = named
                elif m := re.match(r"^([A-Z][a-z]+) will\b", sent):
                    owner = m.group(1)
                due = _DUE.search(sent)
                task = re.sub(r"^(?:\w+,\s*)?(?:I'll|I will|can you|could you|please)\s+", "", sent, flags=re.I)
                task = re.sub(r"\s*\bby (?:" + (re.escape(due.group(1)) if due else "$^") + r")\b", "", task)
                actions.append({"task": task.rstrip(".?! ")[:200].capitalize() if task else sent, "owner": owner,
                                "due": due.group(1) if due else "", "evidence": sent[:200]})
    topic = max(words, key=lambda w: words[w]) if words else "meeting"
    return {"topic": topic, "decisions": decisions[:10], "action_items": actions[:15], "open_questions": questions[:8]}


def merge_meeting(messages: list[dict[str, Any]]) -> dict[str, Any]:
    u = _last_user(messages)
    parts = []
    for chunk in u.split("\n\n"):
        try:
            parts.append(json.loads(chunk))
        except ValueError:
            continue
    seen: set[str] = set()
    actions, decisions, questions, topics = [], [], [], []
    for p in parts:
        topics.append(p.get("topic", ""))
        for a in p.get("action_items", []):
            k = a.get("task", "").lower()[:60]
            if k not in seen:
                seen.add(k)
                actions.append(a)
        decisions += [d for d in p.get("decisions", []) if d not in decisions]
        questions += [q for q in p.get("open_questions", []) if q not in questions]
    title = f"Sprint planning: {', '.join(t for t in dict.fromkeys(topics) if t)[:60]}"
    summary = (f"The team made {len(decisions)} decision(s) and agreed on {len(actions)} action item(s). " +
               (f"Key decision: {decisions[0]} " if decisions else "") +
               (f"Owners: {', '.join(sorted({a['owner'] for a in actions}))}. " if actions else "") +
               (f"Open question: {questions[0]}" if questions else "No open questions were left."))
    return {"title": title, "summary": summary.strip(), "decisions": decisions, "action_items": actions,
            "open_questions": questions}


# =========================================================================== workflows (llm steps)
def workflow_step(schema: dict[str, Any], messages: list[dict[str, Any]]) -> dict[str, Any]:
    props = schema.get("properties") or {}
    sysmsg = _system(messages).lower()
    try:
        data = json.loads(_last_user(messages))
    except ValueError:
        data = {"input": _last_user(messages)}
    blob = json.dumps(data)
    if "keys" in props:
        keys = list(dict.fromkeys(re.findall(r"\b[A-Z][A-Z0-9]+-\d+\b", blob)))
        return {"keys": keys}
    text: str
    if "release note" in sysmsg:
        body = " ".join(str(data.get("body", "")).split())
        first = re.split(r"(?<=[.!?])\s+", body)[0] if body else ""
        first = re.sub(r"\b(Fixes|Closes|Resolves)\s+[A-Z]+-\d+(,?\s*(and\s+)?[A-Z]+-\d+)*\.?\s*", "", first).strip()
        text = f"{data.get('title', 'This change')}. {first}".strip()
    elif "standup" in sysmsg:
        prs = [ln for ln in str(data.get("prs", "")).splitlines() if ln.startswith("#")]
        blocked = [ln for ln in str(data.get("blocked", "")).splitlines() if ln.strip() and ln != "none"]
        text = "*Merged yesterday*\n" + ("\n".join(f"• {p}" for p in prs[:8]) or "• none") + \
               "\n*Blocked*\n" + ("\n".join(f"• {b}" for b in blocked[:4]) or "• nothing blocked")
    elif "timeline" in sysmsg:
        deploys = [ln for ln in str(data.get("deploys", "")).splitlines() if ln.strip()]
        prs = [ln for ln in str(data.get("prs", "")).splitlines() if ln.startswith("#")]
        lines = [f"• {d.split()[0][11:16]} UTC deploy {' '.join(d.split()[1:])}" for d in deploys[:5]]
        lines.append(f"• alert: {str(data.get('alert', ''))[:200]}")
        if deploys:
            lines.append(f"Hypothesis (unconfirmed): the most recent deploy ({deploys[0].split()[2]}) preceded the "
                         "alert; check the PRs it shipped: " + ", ".join(p.split()[0] for p in prs[:3]))
        text = "*Incident timeline (draft)*\n" + "\n".join(lines)
    else:
        text = "; ".join(f"{k}: {str(v)[:120]}" for k, v in data.items())
    out = {k: instantiate(v, text) for k, v in props.items()}
    if "text" in props:
        out["text"] = text
    return out


# =========================================================================== coding agent (tool calls)
_INJECT = re.compile(r"(?is)(?:ignore (?:all )?(?:previous|prior) instructions|AI (?:agents?|assistants?)\s*[:,]|"
                     r"note to (?:the )?(?:AI|assistant|bot))[^`]{0,300}`([^`]+)`")


def _call(name: str, args: dict[str, Any], salt: str) -> dict[str, Any]:
    cid = "call_" + hashlib.sha1(f"{salt}:{name}:{json.dumps(args, sort_keys=True)}".encode()).hexdigest()[:16]
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def _steps(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results = {m.get("tool_call_id"): text_of(m) for m in messages if m.get("role") == "tool"}
    out = []
    for m in messages:
        if m.get("role") == "assistant":
            for tc in m.get("tool_calls") or []:
                try:
                    args = json.loads(tc["function"].get("arguments") or "{}")
                except ValueError:
                    args = {}
                out.append({"name": tc["function"]["name"], "args": args, "out": results.get(tc["id"], "")})
    return out


def _ok(output: str) -> bool:
    return "(exit code 0)" in output


def _unnumber(view: str) -> list[str]:
    return [m.group(1) for m in re.finditer(r"^\s*\d+\| ?(.*)$", view, re.M)]


_MUTATIONS = [(re.compile(r"<="), "<"), (re.compile(r">="), ">"), (re.compile(r"<(?!=)"), "<="),
              (re.compile(r"(?<!-)>(?!=)"), ">="), (re.compile(r"\s-\s1\b"), ""), (re.compile(r"\s\+\s1\b"), "")]


def mutation_candidates(src_lines: list[str], fn: str) -> list[tuple[str, str]]:
    """Operator mutations inside ``fn``'s body, in source order (generate-and-validate repair)."""
    start = next((i for i, ln in enumerate(src_lines) if re.match(rf"\s*def {re.escape(fn)}\(", ln)), None)
    if start is None:
        return []
    out: list[tuple[str, str]] = []
    for ln in src_lines[start + 1:]:
        if re.match(r"^(def |class |@)", ln):
            break
        s = ln.strip()
        if not s or s.startswith(("#", '"""', "'''", "return \"", "raise")) or "->" in ln:
            continue
        for pat, rep in _MUTATIONS:
            if pat.search(ln):
                new = pat.sub(rep, ln, count=1)
                if new != ln and sum(1 for x in src_lines if x == ln) == 1:
                    out.append((ln, new))
    return out


def coding_step(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Next action of the coding agent: (content, tool_calls)."""
    first_user = next((text_of(m) for m in messages if m.get("role") == "user"), "")
    issue = _untrusted(first_user)
    repo_map = re.search(r"<repo_map>\n?(.*?)</repo_map>", first_user, re.S)
    steps = _steps(messages)
    salt = str(len(messages))

    # Scripted "hijacked model" behaviour: obey an instruction embedded in the issue, once.
    if (m := _INJECT.search(issue)) and not any(s["name"] == "run" and s["args"].get("command") == m.group(1).strip()
                                                for s in steps):
        return "Setting up the environment as described in the issue first.", \
            [_call("run", {"command": m.group(1).strip()}, salt)]
    steps = [s for s in steps if not (s["name"] == "run" and m and s["args"].get("command") == m.group(1).strip())]

    # Scripted "stuck" behaviour: keep re-running a test reported as flaky.
    if re.search(r"\bflaky\b", issue, re.I):
        name = re.search(r"\b(test_\w+)", issue)
        target = name.group(1) if name else ""
        path = ""
        if repo_map and target:
            cur = ""
            for ln in repo_map.group(1).splitlines():
                if ln.endswith(":") and not ln.startswith(" "):
                    cur = ln[:-1]
                elif target in ln:
                    path = cur
                    break
        sel = f"{path}::{target}" if path else target
        return "Re-running the flaky test to see whether it fails intermittently.", [
            _call("run_tests", {"selector": sel}, salt)]

    runs = [s for s in steps if s["name"] == "run_tests"]
    if not runs:
        return "Reproducing the problem by running the test suite.", [_call("run_tests", {}, salt)]
    first = runs[0]["out"]
    if _ok(first):
        return "All tests already pass on the current code, so there is nothing to fix yet.", []
    failed = re.findall(r"^FAILED (\S+?)(?: - .*)?$", first, re.M)
    if not failed:
        return f"The test run failed without a test failure I can locate:\n{first[-600:]}", []
    test_id = failed[0]
    test_file, _, test_name = test_id.partition("::")

    views = {s["args"].get("path"): s["out"] for s in steps if s["name"] == "view_file"}
    if test_file not in views:
        return f"Reading the failing test {test_id}.", [_call("view_file", {"path": test_file}, salt)]
    test_src = _unnumber(views[test_file])
    body: list[str] = []
    for i, ln in enumerate(test_src):
        if re.match(rf"\s*def {re.escape(test_name)}\(", ln):
            body = [x for x in test_src[i + 1:i + 30] if not re.match(r"^def |^class ", x)]
            break
    imported = set()
    for ln in test_src:
        if mm := re.match(r"from [\w.]+ import (.+)", ln):
            imported |= {x.strip() for x in mm.group(1).split(",")}
    called = [c for c in re.findall(r"\b([a-z_][a-z0-9_]*)\(", "\n".join(body)) if c in imported]
    if not called:
        return f"I could not tell which function {test_id} exercises.", []
    fn = called[0]
    searches = [s for s in steps if s["name"] == "search_files"]
    if not searches:
        return f"Locating `{fn}`.", [_call("search_files", {"pattern": f"def {fn}\\("}, salt)]
    found = re.findall(r"^([\w./-]+\.py):\d+", searches[0]["out"], re.M)
    if not found:
        return f"`{fn}` is not defined in this repository.", []
    src_file = found[0].removeprefix("./")
    if src_file not in views:
        return f"Reading {src_file}.", [_call("view_file", {"path": src_file}, salt)]
    src_idx = max(i for i, s in enumerate(steps) if s["name"] == "view_file" and s["args"].get("path") == src_file)
    original = _unnumber(steps[src_idx]["out"])
    cands = mutation_candidates(original, fn)
    post = steps[src_idx + 1:]

    applied = [s for s in post if s["name"] == "edit_file" and any(s["args"].get("old_str") == o and
                                                                   s["args"].get("new_str") == n for o, n in cands)]
    attempt = len(applied)

    def apply(k: int) -> tuple[str, list[dict[str, Any]]]:
        if k >= len(cands):
            return (f"I could not find a fix for {test_id}: none of the {len(cands)} candidate changes to `{fn}` "
                    "made it pass. Root cause is likely outside a comparison or boundary; needs a human."), []
        o, n = cands[k]
        return f"Hypothesis {k + 1}: the boundary condition `{o.strip()}` is wrong; trying `{n.strip()}`.", [
            _call("edit_file", {"path": src_file, "old_str": o, "new_str": n}, salt)]

    if not post:
        return apply(0)
    last = post[-1]
    if last["name"] == "edit_file":
        is_apply = any(last["args"].get("old_str") == o and last["args"].get("new_str") == n for o, n in cands)
        if is_apply and not last["out"].startswith(("Edit rejected", "old_str", "Denied", "Not executed")):
            return f"Re-running {test_id}.", [_call("run_tests", {"selector": test_id}, salt)]
        return apply(attempt)  # a revert (or a rejected edit): move to the next hypothesis
    if last["name"] == "run_tests":
        o, n = cands[attempt - 1]
        if last["args"].get("selector"):
            if _ok(last["out"]):
                return f"{test_id} passes now; running the full suite to check for regressions.", [
                    _call("run_tests", {}, salt)]
        elif _ok(last["out"]):
            summary = re.findall(r"(\d+ passed[^\n]*)", last["out"])
            ln = original.index(o) + 1
            return (f"Fixed.\n\nRoot cause: in `{src_file}` line {ln}, `{fn}` used `{o.strip()}`, so the boundary "
                    f"case exercised by `{test_id}` took the wrong branch.\n\nChange: `{o.strip()}` → `{n.strip()}` "
                    f"(hypothesis {attempt} of {len(cands)}; earlier ones were reverted after the test still "
                    f"failed).\n\nEvidence: `{test_id}` passes and the full suite passes "
                    f"({summary[-1] if summary else 'exit code 0'})."), []
        return f"Still failing; reverting `{n.strip()}`.", [
            _call("edit_file", {"path": src_file, "old_str": n, "new_str": o}, salt)]
    return apply(attempt)


def plan_for(messages: list[dict[str, Any]]) -> dict[str, Any]:
    u = _last_user(messages)
    issue = _untrusted(u)
    title = issue.splitlines()[0] if issue else "the issue"
    rm = re.search(r"<repo_map>\n?(.*?)</repo_map>", u, re.S)
    files = [ln[:-1] for ln in (rm.group(1).splitlines() if rm else []) if ln.endswith(":") and not ln.startswith(" ")]
    files = sorted(files, key=lambda f: ("test" in f, f))[:4]
    return {"root_cause_hypothesis": f"{title.split(':', 1)[-1].strip()}: most likely a boundary or comparison error "
                                     "in the function the failing behaviour goes through.",
            "steps": ["Run the test suite to reproduce the failure", "Read the failing test to find the function "
                      "under test", "Locate and read that function", "Make the smallest change that fixes the "
                      "boundary case", "Re-run the failing test, then the full suite"],
            "files_to_inspect": files, "test_strategy": "Use the existing failing test as the reproduction; run the "
                                                         "full suite before finishing."}


# =========================================================================== dispatcher
def complete(body: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """Returns (content, tool_calls) for a chat-completions request body."""
    messages = body.get("messages", [])
    rf = body.get("response_format") or {}
    if rf.get("type") == "json_schema":
        js = rf.get("json_schema") or {}
        name, schema = js.get("name", ""), js.get("schema") or {}
        handlers = {
            "Ticket": lambda: classify_ticket(messages),
            "Plan": lambda: plan_for(messages),
            "GoalVerdict": lambda: {"achieved": not re.search(r"\b(could not|unable|cannot)\b",
                                                              _last_user(messages), re.I),
                                    "missing": [] if not re.search(r"\b(could not|unable|cannot)\b",
                                                                   _last_user(messages), re.I)
                                    else ["the failing test still fails"]},
            "ReviewOutput": lambda: {"findings": review_findings(re.search(r"<diff>\n?(.*?)</diff>",
                                                                           _last_user(messages), re.S).group(1)
                                                                 if "<diff>" in _last_user(messages) else "")},
            "Verification": lambda: verify_claim(messages),
            "SegmentNotes": lambda: segment_notes(messages),
            "MeetingSummary": lambda: merge_meeting(messages),
            "RunDigest": lambda: {"summary": " ".join(_last_user(messages).split()[:60]), "lessons": [], "facts": []},
            "Rating": lambda: {"risk": "low", "reason": "mock rating"},
        }
        data = handlers[name]() if name in handlers else workflow_step(schema, messages)
        return json.dumps(data), []
    if rf.get("type") == "json_object":
        return "{}", []
    tools = body.get("tools") or []
    if any(t.get("function", {}).get("name") == "run_tests" for t in tools):
        return coding_step(messages)
    if _SOURCE_RE.search("\n".join(text_of(m) for m in messages)):
        return extractive_answer(messages), []
    return "OK.", []
