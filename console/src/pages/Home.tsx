import { FlaskConical } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, type Run } from "../lib/api";
import { fmtAgo, fmtNum, fmtUsd, pct, scenarioOf, shortId, triggerSummary } from "../lib/format";
import { useFetch } from "../lib/hooks";
import { AGENT_META, AgentBadge, STATUS_COLORS, StatusBadge } from "../components/relay";
import { Button, Card, Empty, ErrorNote, PageHeader, Spinner, Stat, Table } from "../components/ui";

const tick = { fontSize: 11, fill: "#71717a" };
const STATUSES = ["succeeded", "budget_exceeded", "failed", "waiting_approval", "running", "cancelled"];

export default function Home() {
  const { data, error, loading } = useFetch(() => api.get<any>("/v1/stats"), [], 5000);
  const nav = useNavigate();
  if (loading && !data) return <Spinner />;
  if (error) return <ErrorNote error={error} />;
  const t = data.totals;
  const byAgent = data.by_agent.map((a: any) => ({ ...a, label: AGENT_META[a.agent]?.label ?? a.agent }));
  const statusPie = Object.entries(data.by_status).map(([k, v]) => ({ name: k, value: v as number }));
  const g = data.guards;
  const pd = g.policy_decisions ?? {};

  return (
    <div className="space-y-4">
      <PageHeader title="Home" subtitle="Every run of the five agents on the shared runtime: outcomes, spend and what the guards did."
        actions={<Link to="/scenarios"><Button variant="primary"><FlaskConical className="h-4 w-4" />Launch a demo scenario</Button></Link>} />
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-6">
        <Stat label="Runs" value={fmtNum(t.runs)} hint={`${t.tainted_runs} read untrusted content`} />
        <Stat label="Success rate" value={pct(t.success_rate)} hint={`${t.succeeded} succeeded of finished runs`} />
        <Stat label="LLM cost (nominal)" value={fmtUsd(t.usd, 4)} hint={`${fmtUsd(t.avg_usd_per_run, 5)} per run`} />
        <Stat label="Tokens" value={fmtNum(t.tokens)} hint={`${fmtNum(g.llm_calls)} LLM calls`} />
        <Stat label="Steps · tool calls" value={`${fmtNum(t.steps)} · ${fmtNum(t.tool_calls)}`} hint={`${fmtNum(g.sandbox_commands)} sandbox commands`} />
        <Stat label="Pending approvals" value={<Link className="text-violet-600 hover:underline" to="/approvals">{t.pending_approvals}</Link>} hint={`${g.approvals_requested} requested in total`} />
      </div>

      {!t.runs && (
        <Card><Empty title="No runs yet">Launch a <Link className="text-brand-600 underline" to="/scenarios">demo scenario</Link> or run <code>python scripts/seed_demo.py</code>. Every LLM call, tool call, policy decision and sandbox command shows up here.</Empty></Card>
      )}

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Runs by agent and outcome" className="lg:col-span-2">
          <ResponsiveContainer width="100%" height={230}>
            <BarChart data={byAgent} margin={{ left: -10, right: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e4e4e7" vertical={false} />
              <XAxis dataKey="label" tick={tick} />
              <YAxis tick={tick} allowDecimals={false} />
              <Tooltip />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              {STATUSES.map((s) => <Bar key={s} dataKey={s} stackId="a" name={s.replace("_", " ")} fill={STATUS_COLORS[s]} />)}
            </BarChart>
          </ResponsiveContainer>
        </Card>
        <Card title="Guards at work">
          <div className="grid grid-cols-2 gap-3 text-sm">
            <GuardTile label="Policy: allowed" value={pd.allow ?? 0} tone="text-emerald-600" />
            <GuardTile label="Policy: needed approval" value={pd.approve ?? 0} tone="text-amber-600" />
            <GuardTile label="Policy: denied" value={pd.deny ?? 0} tone="text-red-600" />
            <GuardTile label="Taint events" value={g.taint_events} tone="text-amber-600" />
            <GuardTile label="Budget stops" value={g.budget_stops} tone="text-amber-600" />
            <GuardTile label="Stuck signals" value={g.stuck_signals} tone="text-red-600" />
            <GuardTile label="External effects" value={g.external_effects} tone="text-fuchsia-600" />
            <GuardTile label="Sandbox commands" value={g.sandbox_commands} tone="text-zinc-700 dark:text-zinc-200" />
          </div>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Cost and steps by agent" pad={false}>
          <Table head={["Agent", "Runs", "Steps", "Tokens", "Cost"]}>
            {byAgent.map((a: any) => (
              <tr key={a.agent}>
                <td className="px-3 py-2"><AgentBadge agent={a.agent} /></td>
                <td className="px-3 py-2 tabular-nums">{a.runs}</td>
                <td className="px-3 py-2 tabular-nums">{a.steps}</td>
                <td className="px-3 py-2 tabular-nums">{fmtNum(a.tokens)}</td>
                <td className="px-3 py-2 tabular-nums">{fmtUsd(a.usd)}</td>
              </tr>
            ))}
          </Table>
          {!byAgent.length && <Empty title="No data" />}
        </Card>
        <Card title="LLM calls by route" pad={false}>
          <Table head={["Route", "Calls", "Tokens", "Cost"]}>
            {data.by_route.map((r: any) => (
              <tr key={r.route}><td className="px-3 py-2 font-mono text-xs">{r.route}</td><td className="px-3 py-2 tabular-nums">{r.calls}</td>
                <td className="px-3 py-2 tabular-nums">{fmtNum(r.tokens)}</td><td className="px-3 py-2 tabular-nums">{fmtUsd(r.usd)}</td></tr>
            ))}
          </Table>
          <div className="px-4 py-2 text-[11px] text-zinc-400">Costs are nominal: the mock LLM prices its token counts at list price for the model class each route stands for.</div>
        </Card>
        <Card title="Run outcomes">
          {statusPie.length ? (
            <ResponsiveContainer width="100%" height={200}>
              <PieChart>
                <Pie data={statusPie} dataKey="value" nameKey="name" innerRadius={45} outerRadius={75} paddingAngle={2}>
                  {statusPie.map((s) => <Cell key={s.name} fill={STATUS_COLORS[s.name] ?? "#a1a1aa"} />)}
                </Pie>
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: 11 }} />
              </PieChart>
            </ResponsiveContainer>
          ) : <Empty title="No runs" />}
        </Card>
      </div>

      <Card title="Recent runs" pad={false} actions={<Link className="text-xs text-brand-600 hover:underline" to="/runs">All runs →</Link>}>
        <Table head={["Run", "Agent", "Status", "Scenario / trigger", "Steps", "Cost", "Started"]}>
          {data.recent.map((r: Run) => (
            <tr key={r.id} className="cursor-pointer hover:bg-zinc-50 dark:hover:bg-zinc-800/40" onClick={() => nav(`/runs/${r.id}`)}>
              <td className="px-3 py-2 font-mono text-xs text-brand-600">{shortId(r.id)}</td>
              <td className="px-3 py-2"><AgentBadge agent={r.agent} /></td>
              <td className="px-3 py-2"><StatusBadge status={r.status} /></td>
              <td className="max-w-[420px] truncate px-3 py-2 text-xs text-zinc-600 dark:text-zinc-400">
                {scenarioOf(r.trigger) && <span className="mr-2 font-medium text-zinc-800 dark:text-zinc-200">{scenarioOf(r.trigger)}</span>}{triggerSummary(r.agent, r.trigger)}
              </td>
              <td className="px-3 py-2 tabular-nums">{r.spent?.steps ?? 0}</td>
              <td className="px-3 py-2 tabular-nums">{fmtUsd(r.spent?.usd)}</td>
              <td className="px-3 py-2 text-xs text-zinc-500">{fmtAgo(r.started_at)}</td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}

function GuardTile({ label, value, tone }: { label: string; value: number; tone: string }) {
  return (
    <div className="rounded-md border border-zinc-100 px-3 py-2 dark:border-zinc-800">
      <div className={`text-xl font-semibold tabular-nums ${tone}`}>{value ?? 0}</div>
      <div className="text-[11px] text-zinc-500">{label}</div>
    </div>
  );
}
