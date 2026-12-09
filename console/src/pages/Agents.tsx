import { useNavigate, useParams } from "react-router-dom";
import { api } from "../lib/api";
import { fmtNum, fmtUsd } from "../lib/format";
import { useFetch } from "../lib/hooks";
import { AGENT_META, CodeBlock } from "../components/relay";
import { Badge, Card, ErrorNote, PageHeader, Spinner, Table, cx } from "../components/ui";

const TONE: Record<string, any> = { allow: "green", approve: "amber", deny: "red" };

export default function Agents() {
  const { name } = useParams();
  const nav = useNavigate();
  const { data, error, loading } = useFetch(() => api.get<any[]>("/v1/agents"), []);
  if (loading && !data) return <Spinner />;
  if (error) return <ErrorNote error={error} />;
  const sel = data!.find((a) => a.name === name) ?? data![0];

  return (
    <div className="space-y-4">
      <PageHeader title="Agents & policies" subtitle="Five agents on one runtime. Each is a graph plus a policy file: the tools it may call, what needs a human, and its per-run budget." />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {data!.map((a) => (
          <button key={a.name} onClick={() => nav(`/agents/${a.name}`)}
            className={cx("rounded-lg border bg-white p-3 text-left dark:bg-zinc-900", a.name === sel.name ? "border-brand-500 ring-2 ring-brand-500/20" : "border-zinc-200 hover:border-zinc-300 dark:border-zinc-800")}>
            <div className="flex items-center gap-2 text-sm font-semibold"><span style={{ color: AGENT_META[a.name]?.color }}>{AGENT_META[a.name]?.icon}</span>{a.title}</div>
            <div className="mt-1 text-xs text-zinc-500">{a.runs} runs · {a.succeeded} succeeded</div>
            <div className="mt-1 text-[11px] text-zinc-400">{a.tools.length} tools · ${a.budget.usd} budget</div>
          </button>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-4">
          <Card title={sel.title}>
            <dl className="grid grid-cols-[110px_1fr] gap-y-2 text-sm">
              <dt className="text-zinc-500">Trigger</dt><dd>{sel.trigger}</dd>
              <dt className="text-zinc-500">Output</dt><dd>{sel.output}</dd>
              <dt className="text-zinc-500">Graph</dt><dd className="font-mono text-xs">{sel.graph}</dd>
              <dt className="text-zinc-500">Budget</dt><dd className="font-mono text-xs">{fmtUsd(sel.budget.usd, 2)} · {fmtNum(sel.budget.tokens)} tokens · {sel.budget.steps} steps · {sel.budget.wall_s}s</dd>
            </dl>
          </Card>
          <Card title="Tool permissions (clean run → tainted run)" pad={false}>
            <Table head={["Tool", "Class", "Clean", "Tainted", "Outbound scan"]}>
              {sel.tools.map((t: any) => (
                <tr key={t.name}>
                  <td className="px-3 py-1.5 font-mono text-xs">{t.name}</td>
                  <td className="px-3 py-1.5"><Badge>{t.class}</Badge></td>
                  <td className="px-3 py-1.5"><Badge tone={TONE[t.decision]}>{t.decision}</Badge></td>
                  <td className="px-3 py-1.5"><Badge tone={TONE[t.when_tainted]}>{t.when_tainted}</Badge></td>
                  <td className="px-3 py-1.5 text-xs text-zinc-500">{["write_external", "dangerous"].includes(t.class) && t.scan_outbound ? "secrets + PII" : "—"}</td>
                </tr>
              ))}
            </Table>
            <div className="px-4 py-2 text-[11px] text-zinc-400">Any tool not listed is denied (fail closed). High-risk arguments escalate allow → approve; for dangerous tools they deny.</div>
          </Card>
        </div>
        <Card title={<span className="font-mono text-xs">{sel.policy_file}</span>}><CodeBlock code={sel.policy_yaml} /></Card>
      </div>
    </div>
  );
}
