import { Check, Hand, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, type Approval } from "../lib/api";
import { fmtAgo, shortId, triggerSummary } from "../lib/format";
import { AgentBadge, DecisionBadge, TaintBadge } from "./relay";
import { Badge, Button, ErrorNote, Input } from "./ui";

const KIND_LABEL: Record<string, string> = {
  tool_calls: "Tool call needs approval", stuck: "Agent is stuck", workflow_step: "Workflow step needs approval", plan: "Plan review",
};

/** One pending (or decided) approval with everything a reviewer needs to decide, and the buttons. */
export function ApprovalCard({ a, onDone, showRun = true }: { a: Approval; onDone?: () => void; showRun?: boolean }) {
  const [busy, setBusy] = useState<"approve" | "deny" | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const req = a.request ?? {};
  const isStuck = a.kind === "stuck";

  const decide = async (approved: boolean) => {
    setBusy(approved ? "approve" : "deny");
    setError(null);
    try {
      await api.post(`/v1/approvals/${a.id}`, { approved, actor: "demo-operator", reason: reason || null, hint: isStuck && approved ? (reason || null) : null });
      onDone?.();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="rounded-lg border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900" data-approval={a.id}>
      <div className="flex flex-wrap items-center gap-2 border-b border-zinc-100 px-4 py-2.5 dark:border-zinc-800">
        <Hand className="h-4 w-4 text-violet-600" />
        <span className="text-sm font-semibold">{KIND_LABEL[a.kind] ?? a.kind}</span>
        {a.agent && <AgentBadge agent={a.agent} />}
        {(req.tainted || a.run_tainted) && <TaintBadge sources={req.taint_sources} />}
        {a.status !== "pending" && <Badge tone={a.status === "approved" ? "green" : "red"}>{a.status} by {a.decided_by}</Badge>}
        <span className="ml-auto text-xs text-zinc-500">
          {showRun && <Link className="mr-2 font-mono text-brand-600 hover:underline" to={`/runs/${a.run_id}`}>run {shortId(a.run_id)}</Link>}
          {fmtAgo(a.created_at)}
        </span>
      </div>
      <div className="space-y-2 px-4 py-3 text-sm">
        {a.agent && a.trigger && <div className="text-xs text-zinc-500">{triggerSummary(a.agent, a.trigger)}</div>}
        {(req.calls ?? []).map((c: any) => (
          <div key={c.call_id} className="rounded-md border border-zinc-100 bg-zinc-50 p-2.5 dark:border-zinc-800 dark:bg-zinc-950">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="font-mono text-[13px] font-semibold">{c.tool}</span><DecisionBadge decision={c.decision} />
              {c.class && <Badge>{c.class}</Badge>}{c.risk && <Badge tone={c.risk === "LOW" ? "gray" : c.risk === "MEDIUM" ? "amber" : "red"}>risk {c.risk}</Badge>}
            </div>
            {(c.reasons ?? []).length > 0 && <ul className="mt-1 list-disc pl-5 text-xs text-zinc-600 dark:text-zinc-400">{c.reasons.map((r: string, i: number) => <li key={i}>{r}</li>)}</ul>}
            <pre className="mt-1.5 max-h-48 overflow-auto whitespace-pre-wrap break-words font-mono text-[11.5px] text-zinc-700 dark:text-zinc-300">{JSON.stringify(c.args, null, 2)}</pre>
          </div>
        ))}
        {isStuck && <div className="rounded-md bg-red-50 px-3 py-2 text-xs text-red-800 dark:bg-red-950 dark:text-red-300"><b>{req.kind}</b>: {req.detail}. Approve to continue with your hint below; reject to abort the run.</div>}
        {a.kind === "workflow_step" && (
          <div className="text-sm">
            <div>{req.message ?? `Approve step ${req.step}?`}</div>
            {req.preview && <pre className="mt-1.5 max-h-48 overflow-auto whitespace-pre-wrap rounded bg-zinc-50 p-2 font-mono text-[11.5px] dark:bg-zinc-950">{JSON.stringify(req.preview, null, 2)}</pre>}
          </div>
        )}
        {a.status === "pending" && (
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <Input className="h-8 max-w-md flex-1 text-xs" placeholder={isStuck ? "Hint for the agent (optional)" : "Reason (optional, recorded in the audit log)"} value={reason} onChange={(e) => setReason(e.target.value)} />
            <Button size="sm" variant="primary" onClick={() => decide(true)} loading={busy === "approve"} data-action="approve"><Check className="h-3.5 w-3.5" />Approve</Button>
            <Button size="sm" variant="danger" onClick={() => decide(false)} loading={busy === "deny"} data-action="deny"><X className="h-3.5 w-3.5" />{isStuck ? "Abort run" : "Deny"}</Button>
          </div>
        )}
        {a.reason && a.status !== "pending" && <div className="text-xs text-zinc-500">Reason: {a.reason}</div>}
        <ErrorNote error={error} />
      </div>
    </div>
  );
}
