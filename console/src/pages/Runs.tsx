import { useNavigate, useSearchParams } from "react-router-dom";
import { api, type Run } from "../lib/api";
import { fmtAgo, fmtDur, fmtNum, fmtUsd, runDuration, scenarioOf, shortId, triggerSummary } from "../lib/format";
import { useFetch } from "../lib/hooks";
import { AgentBadge, StatusBadge, TaintBadge } from "../components/relay";
import { Card, Empty, ErrorNote, PageHeader, Select, Spinner, Table } from "../components/ui";

const AGENTS = ["", "coding", "review", "support", "meetings", "workflows"];
const STATUSES = ["", "queued", "running", "waiting_approval", "succeeded", "failed", "budget_exceeded", "cancelled"];

export default function Runs() {
  const [params, setParams] = useSearchParams();
  const agent = params.get("agent") ?? "";
  const status = params.get("status") ?? "";
  const nav = useNavigate();
  const q = new URLSearchParams({ limit: "200", ...(agent ? { agent } : {}), ...(status ? { status } : {}) });
  const { data, error, loading } = useFetch(() => api.get<Run[]>(`/v1/runs?${q}`), [agent, status], 4000);
  const set = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p); };

  return (
    <div className="space-y-4">
      <PageHeader title="Runs" subtitle="One row per agent run. Status and spend are projections of each run's append-only event log."
        actions={<>
          <Select className="w-40" value={agent} onChange={(e) => set("agent", e.target.value)} options={AGENTS.map((a) => ({ value: a, label: a || "All agents" }))} />
          <Select className="w-48" value={status} onChange={(e) => set("status", e.target.value)} options={STATUSES.map((s) => ({ value: s, label: s ? s.replace("_", " ") : "All statuses" }))} />
        </>} />
      <ErrorNote error={error} />
      <Card pad={false}>
        {loading && !data ? <Spinner /> : (
          <Table head={["Run", "Agent", "Status", "Scenario / trigger", "Steps", "Tools", "Tokens", "Cost", "Duration", "Started"]}>
            {(data ?? []).map((r) => (
              <tr key={r.id} className="cursor-pointer hover:bg-zinc-50 dark:hover:bg-zinc-800/40" onClick={() => nav(`/runs/${r.id}`)}>
                <td className="px-3 py-2 font-mono text-xs text-brand-600">{shortId(r.id)}{r.parent_run_id && <span className="ml-1 text-zinc-400">↳</span>}</td>
                <td className="px-3 py-2"><AgentBadge agent={r.agent} /></td>
                <td className="whitespace-nowrap px-3 py-2"><StatusBadge status={r.status} /> {r.tainted && <TaintBadge />}</td>
                <td className="max-w-[360px] truncate px-3 py-2 text-xs text-zinc-600 dark:text-zinc-400">
                  {scenarioOf(r.trigger) && <span className="mr-2 font-medium text-zinc-800 dark:text-zinc-200">{scenarioOf(r.trigger)}</span>}{triggerSummary(r.agent, r.trigger)}
                </td>
                <td className="px-3 py-2 tabular-nums">{r.spent?.steps ?? 0}</td>
                <td className="px-3 py-2 tabular-nums">{r.spent?.tool_calls ?? 0}</td>
                <td className="px-3 py-2 tabular-nums">{fmtNum(r.spent?.tokens ?? 0)}</td>
                <td className="px-3 py-2 tabular-nums">{fmtUsd(r.spent?.usd)}</td>
                <td className="px-3 py-2 tabular-nums text-xs">{fmtDur(runDuration(r))}</td>
                <td className="whitespace-nowrap px-3 py-2 text-xs text-zinc-500">{fmtAgo(r.started_at)}</td>
              </tr>
            ))}
          </Table>
        )}
        {data && !data.length && <Empty title="No runs match">Launch one from Demo scenarios.</Empty>}
      </Card>
    </div>
  );
}
