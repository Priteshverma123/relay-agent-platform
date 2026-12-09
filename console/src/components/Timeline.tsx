import { ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";
import type { RunEvent } from "../lib/api";
import { fmtNum, fmtUsd } from "../lib/format";
import { DecisionBadge, EVENT_META, SeverityBadge, StatusBadge } from "./relay";
import { Badge, cx } from "./ui";

export const GROUPS = [
  { key: "llm", label: "LLM" }, { key: "tools", label: "Tools" }, { key: "policy", label: "Policy & taint" },
  { key: "sandbox", label: "Sandbox" }, { key: "guards", label: "Guards" }, { key: "approvals", label: "Approvals" },
  { key: "effects", label: "Effects" }, { key: "run", label: "Run" },
];

function trunc(s: unknown, n = 160) {
  const t = typeof s === "string" ? s : JSON.stringify(s);
  return t && t.length > n ? `${t.slice(0, n)}…` : t;
}

function Summary({ e }: { e: RunEvent }) {
  const p = e.payload ?? {};
  switch (e.type) {
    case "run_started":
      return <span>agent <b>{p.agent}</b>{p.tainted ? " · tainted at start" : ""}</span>;
    case "phase":
      if (p.phase === "step") return <span>workflow step <b className="font-mono">{p.step}</b> ({p.kind}) → <Badge tone={p.status === "done" ? "green" : p.status === "failed" ? "red" : "violet"}>{p.status}</Badge></span>;
      if (p.phase === "review") return <span>review: <b>{p.findings}</b> findings · risk {p.risk}/100 ({p.level}) · {Object.entries(p.by_source ?? {}).map(([k, v]) => `${k} ${v}`).join(", ")}</span>;
      if (p.phase === "verify") return <span>verify: tests {p.tests_passed ? <Badge tone="green">passing</Badge> : <Badge tone="red">failing</Badge>}</span>;
      if (p.phase === "triage") return <span>triage: intent <b>{p.intent}</b>, urgency {p.urgency}</span>;
      if (p.phase === "plan") return <span>plan: {trunc(p.plan?.root_cause_hypothesis, 140)}</span>;
      return <span>{String(p.phase).replace(/_/g, " ")} {p.status ? <Badge>{p.status}</Badge> : null} {p.result ? <span className="text-zinc-500">{trunc(p.result, 120)}</span> : null}</span>;
    case "llm_call":
      return <span><span className="font-mono">{p.route}</span> · {p.purpose} · {fmtNum(e.tokens)} tok · {fmtUsd(e.cost_usd, 5)} · {p.latency_ms}ms{p.tool_calls?.length ? <> → <span className="font-mono">{p.tool_calls.join(", ")}</span></> : null}{p.error ? <Badge tone="red">{p.error}</Badge> : null}</span>;
    case "message":
      return <span>{p.content ? trunc(p.content, 220) : <span className="text-zinc-400">(tool calls only)</span>}</span>;
    case "action":
      return <span><span className="font-mono font-medium">{p.tool}</span><span className="text-zinc-500">({trunc(p.args, 140)})</span></span>;
    case "decision":
      return <span className="flex flex-wrap items-center gap-1.5"><span className="font-mono">{p.tool}</span><DecisionBadge decision={p.decision} />
        {p.class && <Badge>{p.class}</Badge>}{p.risk && p.risk !== "LOW" && <Badge tone={p.risk === "HIGH" || p.risk === "UNKNOWN" ? "red" : "amber"}>risk {p.risk}</Badge>}
        {p.tainted && <Badge tone="amber">tainted run</Badge>}{p.approved_by_human && <Badge tone="violet">approved by human</Badge>}
        <span className="text-zinc-500">{(p.reasons ?? []).slice(0, 3).join("; ")}</span></span>;
    case "observation":
      return <span>{p.tool && <span className="mr-1 font-mono">{p.tool}</span>}{p.is_error ? <Badge tone="red">error</Badge> : null} <span className="text-zinc-500">{trunc(p.output ?? (p.confidence != null ? `confidence ${p.confidence}` : p), 180)}</span></span>;
    case "sandbox":
      return <span className="font-mono"><span className="text-zinc-400">$</span> {trunc(p.cmd, 150)} <Badge tone={p.exit_code === 0 ? "green" : "red"}>exit {p.exit_code}</Badge> <span className="text-zinc-400">{Math.round(p.duration_ms ?? 0)}ms</span></span>;
    case "tainted":
      return <span>run marked <b>tainted</b> by <span className="font-mono">{p.source}</span>{p.issue ? ` (${p.issue})` : ""}: external writes now follow the stricter policy</span>;
    case "budget":
      return <span>budget exhausted on <b>{p.exhausted}</b>: stopping gracefully with a partial result</span>;
    case "stuck":
      return <span><b>{p.kind}</b>: {p.detail} → recovery <Badge tone={p.recovery === "abort" ? "red" : p.recovery === "ask_human" ? "violet" : "amber"}>{p.recovery}</Badge></span>;
    case "approval_requested":
      return <span>waiting for a human ({p.kind}) · {(p.request?.calls ?? []).map((c: any) => c.tool).join(", ")}{p.request?.detail ? ` · ${p.request.detail}` : ""}{p.request?.message ? ` · ${p.request.message}` : ""}</span>;
    case "approval_decided":
      return <span>{p.approved ? <Badge tone="green">approved</Badge> : <Badge tone="red">rejected</Badge>} by {p.actor}{p.reason ? ` · "${p.reason}"` : ""}{p.hint ? ` · hint: "${p.hint}"` : ""}</span>;
    case "external_effect":
      return <span><Badge tone="violet">{p.integration}</Badge> <span className="font-mono">{p.action}</span> → {p.target} {p.dry_run && <Badge>dry-run</Badge>}</span>;
    case "run_finished":
      return <span><StatusBadge status={p.status} /> <span className="text-zinc-500">{trunc(p.result, 160)}</span></span>;
    default:
      return <span className="text-zinc-500">{trunc(p, 160)}</span>;
  }
}

export function EventRow({ e }: { e: RunEvent }) {
  const [open, setOpen] = useState(false);
  const m = EVENT_META[e.type] ?? { label: e.type, icon: null, tone: "text-zinc-500", group: "run" };
  const severity = e.type === "decision" && e.payload?.decision === "deny" ? "deny" : null;
  return (
    <div className={cx("border-b border-zinc-100 last:border-0 dark:border-zinc-800", severity && "bg-red-50/40 dark:bg-red-950/20",
      e.type === "approval_requested" && "bg-violet-50/50 dark:bg-violet-950/20", e.type === "stuck" && "bg-red-50/40 dark:bg-red-950/20",
      e.type === "budget" && "bg-amber-50/60 dark:bg-amber-950/20")}>
      <button onClick={() => setOpen(!open)} className="flex w-full items-start gap-2 px-3 py-1.5 text-left text-[12.5px] hover:bg-zinc-50 dark:hover:bg-zinc-800/40">
        <span className="mt-0.5 w-7 shrink-0 text-right font-mono text-[11px] text-zinc-400">{e.seq}</span>
        <span className="mt-0.5 text-zinc-400">{open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}</span>
        <span className={cx("mt-0.5 flex w-36 shrink-0 items-center gap-1.5 font-medium", m.tone)}>{m.icon}{m.label}</span>
        <span className="min-w-0 flex-1 break-words text-zinc-800 dark:text-zinc-200"><Summary e={e} /></span>
        {e.ts && <span className="shrink-0 font-mono text-[10.5px] text-zinc-400">{new Date(e.ts).toLocaleTimeString([], { hour12: false })}</span>}
      </button>
      {open && (
        <pre className="mx-3 mb-2 ml-[4.75rem] max-h-96 overflow-auto whitespace-pre-wrap break-words rounded bg-zinc-50 p-2 font-mono text-[11.5px] text-zinc-700 dark:bg-zinc-950 dark:text-zinc-300">
          {e.type === "sandbox" ? `$ ${e.payload.cmd}\n\n${e.payload.output ?? ""}` : JSON.stringify(e.payload, null, 2)}
        </pre>
      )}
    </div>
  );
}

export function Findings({ findings }: { findings: any[] }) {
  return (
    <div className="divide-y divide-zinc-100 dark:divide-zinc-800">
      {findings.map((f, i) => (
        <div key={i} className="flex items-start gap-3 px-4 py-2.5 text-sm">
          <SeverityBadge severity={f.severity} />
          <div className="min-w-0 flex-1">
            <div className="font-mono text-xs text-zinc-500">{f.path}:{f.line} · {f.source}{f.rule && f.source !== "llm" ? `:${f.rule}` : ""} · {f.category} · conf {Number(f.confidence).toFixed(2)}</div>
            <div className="mt-0.5 text-zinc-800 dark:text-zinc-200">{String(f.message).replace(/\*\*/g, "")}</div>
          </div>
        </div>
      ))}
    </div>
  );
}
