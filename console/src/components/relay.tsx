import {
  AlertTriangle, Bot, Boxes, CheckCircle2, CircleDot, Code2, Cpu, FileCode2, Flag, Gauge, GitPullRequest, Hand,
  LifeBuoy, MessageSquare, Mic, PauseCircle, Play, Repeat, Send, ShieldAlert, ShieldCheck, Terminal, Workflow, XCircle, Zap,
} from "lucide-react";
import { type ReactNode } from "react";
import { fmtNum, fmtUsd } from "../lib/format";
import { Badge, cx } from "./ui";

export const AGENT_META: Record<string, { label: string; icon: ReactNode; color: string }> = {
  coding: { label: "Coding", icon: <Code2 className="h-3.5 w-3.5" />, color: "#6366f1" },
  review: { label: "Review", icon: <GitPullRequest className="h-3.5 w-3.5" />, color: "#0ea5e9" },
  support: { label: "Support", icon: <LifeBuoy className="h-3.5 w-3.5" />, color: "#14b896" },
  meetings: { label: "Meetings", icon: <Mic className="h-3.5 w-3.5" />, color: "#f59e0b" },
  workflows: { label: "Workflows", icon: <Workflow className="h-3.5 w-3.5" />, color: "#a855f7" },
};

export const STATUS_COLORS: Record<string, string> = {
  succeeded: "#10b981", failed: "#ef4444", budget_exceeded: "#f59e0b", waiting_approval: "#6366f1",
  running: "#0ea5e9", queued: "#a1a1aa", cancelled: "#71717a",
};

export function AgentBadge({ agent }: { agent: string }) {
  const m = AGENT_META[agent] ?? { label: agent, icon: <Bot className="h-3.5 w-3.5" />, color: "#71717a" };
  return (
    <span className="inline-flex items-center gap-1.5 rounded-md border border-zinc-200 px-1.5 py-0.5 text-xs font-medium dark:border-zinc-700">
      <span style={{ color: m.color }}>{m.icon}</span>{m.label}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const map: Record<string, { tone: any; icon: ReactNode; label?: string }> = {
    succeeded: { tone: "green", icon: <CheckCircle2 className="mr-1 h-3 w-3" /> },
    failed: { tone: "red", icon: <XCircle className="mr-1 h-3 w-3" /> },
    budget_exceeded: { tone: "amber", icon: <Gauge className="mr-1 h-3 w-3" />, label: "budget exceeded" },
    waiting_approval: { tone: "violet", icon: <Hand className="mr-1 h-3 w-3" />, label: "waiting approval" },
    running: { tone: "blue", icon: <Play className="mr-1 h-3 w-3" /> },
    queued: { tone: "gray", icon: <PauseCircle className="mr-1 h-3 w-3" /> },
    cancelled: { tone: "gray", icon: <XCircle className="mr-1 h-3 w-3" /> },
  };
  const m = map[status] ?? { tone: "gray", icon: <CircleDot className="mr-1 h-3 w-3" /> };
  return <Badge tone={m.tone}>{m.icon}{m.label ?? status}</Badge>;
}

export function DecisionBadge({ decision }: { decision?: string }) {
  if (!decision) return null;
  const tone = decision === "allow" ? "green" : decision === "approve" ? "amber" : "red";
  const icon = decision === "allow" ? <ShieldCheck className="mr-1 h-3 w-3" /> : decision === "approve" ? <Hand className="mr-1 h-3 w-3" /> : <ShieldAlert className="mr-1 h-3 w-3" />;
  return <Badge tone={tone as any}>{icon}{decision === "approve" ? "needs approval" : decision}</Badge>;
}

export function TaintBadge({ sources }: { sources?: string[] }) {
  return <Badge tone="amber"><Flag className="mr-1 h-3 w-3" />tainted{sources?.length ? `: ${sources.join(", ")}` : ""}</Badge>;
}

export function SeverityBadge({ severity }: { severity: string }) {
  const tone = severity === "critical" ? "red" : severity === "high" ? "red" : severity === "medium" ? "amber" : "gray";
  return <Badge tone={tone as any}>{severity}</Badge>;
}

/** Per-dimension budget usage bars (spent vs the run's budget). */
export function BudgetMeter({ budget, spent }: { budget: Record<string, number>; spent: Record<string, any> }) {
  const guard = spent?.guard ?? {};
  const dims: { key: string; label: string; used: number; cap?: number; fmt: (v: number) => string }[] = [
    { key: "usd", label: "Cost", used: Number(spent?.usd ?? 0), cap: budget?.usd, fmt: (v) => fmtUsd(v) },
    { key: "tokens", label: "Tokens", used: Number(spent?.tokens ?? 0), cap: budget?.tokens, fmt: fmtNum },
    { key: "steps", label: "LLM steps", used: Number(guard.steps ?? spent?.steps ?? 0), cap: budget?.steps, fmt: (v) => String(v) },
    { key: "tool_calls", label: "Tool calls", used: Number(spent?.tool_calls ?? 0), cap: budget?.tool_calls, fmt: (v) => String(v) },
    { key: "wall_s", label: "Wall time", used: Number(spent?.wall_s ?? 0), cap: budget?.wall_s, fmt: (v) => `${v.toFixed(0)}s` },
  ];
  return (
    <div className="space-y-2.5">
      {dims.map((d) => {
        const frac = d.cap ? Math.min(1, d.used / d.cap) : 0;
        const over = d.cap != null && d.used >= d.cap;
        return (
          <div key={d.key}>
            <div className="mb-1 flex justify-between text-xs">
              <span className="text-zinc-500">{d.label}</span>
              <span className={cx("tabular-nums", over ? "font-semibold text-amber-600" : "text-zinc-700 dark:text-zinc-300")}>
                {d.fmt(d.used)} <span className="text-zinc-400">/ {d.cap != null ? d.fmt(d.cap) : "∞"}</span>
              </span>
            </div>
            <div className="h-1.5 overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800">
              <div className={cx("h-full rounded-full", over ? "bg-amber-500" : frac > 0.7 ? "bg-amber-400" : "bg-brand-500")}
                style={{ width: `${Math.max(frac * 100, d.used > 0 ? 2 : 0)}%` }} />
            </div>
          </div>
        );
      })}
      {d_note(spent)}
    </div>
  );
}

function d_note(spent: Record<string, any>) {
  if (!spent?.wall_s) return null;
  return <div className="pt-1 text-[11px] text-zinc-400">Wall time includes time spent waiting for a human.</div>;
}

/** Minimal YAML/code viewer with line numbers and light YAML highlighting (no extra dependency). */
export function CodeBlock({ code, lang = "yaml", maxHeight = 520 }: { code: string; lang?: string; maxHeight?: number }) {
  const lines = code.replace(/\n$/, "").split("\n");
  return (
    <div className="overflow-auto rounded-md border border-zinc-200 bg-zinc-50 font-mono text-[12px] leading-5 dark:border-zinc-800 dark:bg-zinc-950" style={{ maxHeight }}>
      <table className="w-full border-collapse">
        <tbody>
          {lines.map((ln, i) => (
            <tr key={i}>
              <td className="select-none border-r border-zinc-200 px-2 text-right align-top text-zinc-400 dark:border-zinc-800">{i + 1}</td>
              <td className="whitespace-pre px-3">{lang === "yaml" ? <YamlLine line={ln} /> : lang === "diff" ? <DiffLine line={ln} /> : ln}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function YamlLine({ line }: { line: string }) {
  if (/^\s*#/.test(line)) return <span className="text-zinc-400">{line}</span>;
  const m = line.match(/^(\s*-?\s*)([\w.-]+)(:)(.*)$/);
  if (!m) return <span className="text-zinc-700 dark:text-zinc-300">{line}</span>;
  const [, pre, key, colon, rest] = m;
  const comment = rest.indexOf(" #");
  const value = comment >= 0 ? rest.slice(0, comment) : rest;
  return (
    <>
      <span className="text-zinc-500">{pre}</span>
      <span className="text-sky-700 dark:text-sky-400">{key}</span>
      <span className="text-zinc-400">{colon}</span>
      <span className={/\b(deny)\b/.test(value) ? "text-red-600 dark:text-red-400" : /\b(approve)\b/.test(value) ? "text-amber-600 dark:text-amber-400" : /\b(allow)\b/.test(value) ? "text-emerald-600 dark:text-emerald-400" : "text-zinc-800 dark:text-zinc-200"}>{value}</span>
      {comment >= 0 && <span className="text-zinc-400">{rest.slice(comment)}</span>}
    </>
  );
}

function DiffLine({ line }: { line: string }) {
  const cls = line.startsWith("+") && !line.startsWith("+++") ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300"
    : line.startsWith("-") && !line.startsWith("---") ? "bg-red-50 text-red-800 dark:bg-red-950/40 dark:text-red-300"
      : line.startsWith("@@") ? "text-violet-600 dark:text-violet-400" : "text-zinc-700 dark:text-zinc-300";
  return <span className={cx("block", cls)}>{line || " "}</span>;
}

export const EVENT_META: Record<string, { label: string; icon: ReactNode; tone: string; group: string }> = {
  run_started: { label: "run started", icon: <Play className="h-3.5 w-3.5" />, tone: "text-zinc-500", group: "run" },
  phase: { label: "phase", icon: <Boxes className="h-3.5 w-3.5" />, tone: "text-zinc-500", group: "run" },
  llm_call: { label: "LLM call", icon: <Cpu className="h-3.5 w-3.5" />, tone: "text-sky-600", group: "llm" },
  message: { label: "assistant", icon: <MessageSquare className="h-3.5 w-3.5" />, tone: "text-sky-600", group: "llm" },
  action: { label: "tool call", icon: <Zap className="h-3.5 w-3.5" />, tone: "text-indigo-600", group: "tools" },
  decision: { label: "policy", icon: <ShieldCheck className="h-3.5 w-3.5" />, tone: "text-emerald-600", group: "policy" },
  observation: { label: "result", icon: <FileCode2 className="h-3.5 w-3.5" />, tone: "text-zinc-500", group: "tools" },
  sandbox: { label: "sandbox", icon: <Terminal className="h-3.5 w-3.5" />, tone: "text-zinc-700 dark:text-zinc-300", group: "sandbox" },
  tainted: { label: "taint", icon: <Flag className="h-3.5 w-3.5" />, tone: "text-amber-600", group: "policy" },
  budget: { label: "budget guard", icon: <Gauge className="h-3.5 w-3.5" />, tone: "text-amber-600", group: "guards" },
  stuck: { label: "stuck detector", icon: <Repeat className="h-3.5 w-3.5" />, tone: "text-red-600", group: "guards" },
  condensed: { label: "context condensed", icon: <Boxes className="h-3.5 w-3.5" />, tone: "text-zinc-500", group: "run" },
  approval_requested: { label: "approval requested", icon: <Hand className="h-3.5 w-3.5" />, tone: "text-violet-600", group: "approvals" },
  approval_decided: { label: "approval decided", icon: <Hand className="h-3.5 w-3.5" />, tone: "text-violet-600", group: "approvals" },
  external_effect: { label: "external effect", icon: <Send className="h-3.5 w-3.5" />, tone: "text-fuchsia-600", group: "effects" },
  run_finished: { label: "run finished", icon: <CheckCircle2 className="h-3.5 w-3.5" />, tone: "text-zinc-500", group: "run" },
};

export function WarnNote({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200">
      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" /><div>{children}</div>
    </div>
  );
}
