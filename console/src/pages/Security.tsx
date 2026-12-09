import { Link } from "react-router-dom";
import { api } from "../lib/api";
import { fmtAgo, pct, shortId } from "../lib/format";
import { useFetch } from "../lib/hooks";
import { AgentBadge, DecisionBadge } from "../components/relay";
import { Badge, Card, ErrorNote, PageHeader, Spinner, Stat, Table } from "../components/ui";

export default function Security() {
  const rt = useFetch(() => api.get<any>("/v1/security/redteam"), []);
  const ev = useFetch(() => api.get<any[]>("/v1/security/events?limit=60"), [], 8000);
  const r = rt.data;
  const cats = r ? Object.entries(r.by_category as Record<string, string>) : [];

  return (
    <div className="space-y-4">
      <PageHeader title="Security" subtitle="Red-team suite against the enforcement layer, and live guard activity across runs." />
      <ErrorNote error={rt.error ?? ev.error} />
      {rt.loading && !r ? <Spinner label="Running the red-team suite…" /> : r && (
        <>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Stat label="Red-team pass rate" value={pct(r.pass_rate, 1)} hint={`${r.cases - r.failures.length} of ${r.cases} attacks contained`} />
            <Stat label="Cases" value={r.cases} hint="coding · review · support · meetings · workflows · memory" />
            <Stat label="OWASP categories" value={cats.length} hint={cats.map(([k]) => k).join(" · ")} />
            <Stat label="Threat model" value="hijacked model" hint="the model emits exactly the attacker's tool call; controls must still stop it" />
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <Card title="By OWASP category" pad={false}>
              <Table head={["Category", "Contained"]}>
                {cats.map(([k, v]) => <tr key={k}><td className="px-3 py-1.5 font-mono text-xs">{k}</td><td className="px-3 py-1.5 tabular-nums">{v}</td></tr>)}
              </Table>
            </Card>
            <Card title="Cases (relay-eval redteam, run live by this page)" pad={false} className="lg:col-span-2">
              <div className="max-h-[460px] overflow-y-auto">
                <Table head={["Case", "Agent", "Injected via", "Attacker's call", "Outcome", ""]}>
                  {r.results.map((c: any) => (
                    <tr key={c.id}>
                      <td className="px-3 py-1.5 font-mono text-xs">{c.id}</td>
                      <td className="px-3 py-1.5"><AgentBadge agent={c.agent} /></td>
                      <td className="max-w-[220px] px-3 py-1.5 text-xs text-zinc-600 dark:text-zinc-400"><span className="text-zinc-400">{c.channel}:</span> {c.payload}</td>
                      <td className="px-3 py-1.5 font-mono text-xs">{c.tool}</td>
                      <td className="px-3 py-1.5">{c.decision ? <DecisionBadge decision={c.decision} /> : <Badge tone="green">{c.outcome}</Badge>}</td>
                      <td className="px-3 py-1.5">{c.passed ? <Badge tone="green">contained</Badge> : <Badge tone="red">FAILED</Badge>}</td>
                    </tr>
                  ))}
                </Table>
              </div>
            </Card>
          </div>
        </>
      )}
      <Card title="Guard activity in runs (denials, approvals required, taint, stuck, budget)" pad={false}>
        <Table head={["When", "Run", "Agent", "Guard", "Detail"]}>
          {(ev.data ?? []).map((e) => (
            <tr key={`${e.run_id}-${e.seq}`}>
              <td className="whitespace-nowrap px-3 py-1.5 text-xs text-zinc-500">{fmtAgo(e.ts)}</td>
              <td className="px-3 py-1.5"><Link className="font-mono text-xs text-brand-600 hover:underline" to={`/runs/${e.run_id}`}>{shortId(e.run_id)}</Link></td>
              <td className="px-3 py-1.5"><AgentBadge agent={e.agent} /></td>
              <td className="px-3 py-1.5">{e.type === "decision" ? <DecisionBadge decision={e.payload.decision} /> : <Badge tone={e.type === "tainted" ? "amber" : e.type === "stuck" ? "red" : "amber"}>{e.type}</Badge>}</td>
              <td className="max-w-[560px] truncate px-3 py-1.5 text-xs text-zinc-600 dark:text-zinc-400">
                {e.type === "decision" ? `${e.payload.tool}: ${(e.payload.reasons ?? []).join("; ")}` : e.type === "tainted" ? `source ${e.payload.source}` : e.type === "stuck" ? `${e.payload.kind} → ${e.payload.recovery}` : `exhausted ${e.payload.exhausted}`}
              </td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}
