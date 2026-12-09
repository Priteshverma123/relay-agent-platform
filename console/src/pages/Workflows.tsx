import { CheckCircle2, Play, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../lib/api";
import { useFetch } from "../lib/hooks";
import { CodeBlock } from "../components/relay";
import { Badge, Button, Card, ErrorNote, PageHeader, Spinner, cx } from "../components/ui";

const SAMPLE_EVENTS: Record<string, any> = {
  "pr-merged-release-notes": { repo: "acme/shop-api", pull_request: { number: 121, merged: true, title: "Fix rounding of VAT on multi-currency carts", body: "Fixes OPS-212 and OPS-219. VAT is now rounded per line in the cart currency before conversion." } },
  "incident-timeline": { repo: "acme/shop-api", channel: "#incidents", ts: "1733072400.000100", since: "2026-11-30", text: "ALERT checkout-api p95 latency 4.8s (SLO 1.5s) since 13:50 UTC" },
  "daily-standup-digest": { repo: "acme/shop-api", since: "2026-11-30" },
  "email-triage": { from: "customer@example.com", subject: "Export broken", body: "The invoice PDF export returns a 500 error since this morning." },
  "meeting-notes-to-jira": { audio_path: "", attendees: [] },
};

export default function Workflows() {
  const { name } = useParams();
  const nav = useNavigate();
  const list = useFetch(() => api.get<any[]>("/v1/workflows"), []);
  const current = name ?? list.data?.[0]?.name;
  const wf = useFetch(() => (current ? api.get<any>(`/v1/workflows/${current}`) : Promise.resolve(null)), [current]);
  const [draft, setDraft] = useState("");
  const [lint, setLint] = useState<any>(null);
  const [event, setEvent] = useState("{}");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (wf.data) { setDraft(wf.data.yaml); setLint(null); setEvent(JSON.stringify(SAMPLE_EVENTS[wf.data.name] ?? {}, null, 2)); }
  }, [wf.data]);

  const runLint = async () => setLint(await api.post("/v1/workflows/lint", { yaml: draft }));
  const run = async () => {
    setBusy(true); setErr(null);
    try { const r = await api.post<any>(`/v1/workflows/${current}/run`, JSON.parse(event)); nav(`/runs/${r.run_id}`); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };

  if (list.loading && !list.data) return <Spinner />;
  return (
    <div className="space-y-4">
      <PageHeader title="Workflows" subtitle="Declarative YAML in config/workflows: tool, llm, agent, branch, foreach and approval steps. Deterministic where possible, LLM only for judgment; durable suspend/resume on approvals." />
      <ErrorNote error={list.error ?? err} />
      <div className="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
        <Card pad={false} title="Workflows">
          <div className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {(list.data ?? []).map((w) => (
              <button key={w.name} onClick={() => nav(`/workflows/${w.name}`)} className={cx("block w-full px-4 py-2.5 text-left hover:bg-zinc-50 dark:hover:bg-zinc-800/40", w.name === current && "bg-brand-50 dark:bg-brand-700/20")}>
                <div className="font-mono text-xs font-semibold">{w.name}</div>
                <div className="mt-0.5 text-[11px] text-zinc-500">{w.trigger_label} · {w.steps} steps</div>
              </button>
            ))}
          </div>
        </Card>
        {wf.data && (
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
            <Card title={<span className="flex items-center gap-2"><span className="font-mono text-xs">{wf.data.name}.yaml</span>{wf.data.lint.length ? <Badge tone="red">lint errors</Badge> : <Badge tone="green">lint clean</Badge>}</span>}
              actions={<Button size="sm" onClick={runLint}>Lint edited YAML</Button>}>
              <p className="mb-2 text-sm text-zinc-600 dark:text-zinc-400">{wf.data.description}</p>
              <CodeBlock code={wf.data.yaml} maxHeight={360} />
              <div className="mt-3 text-xs font-medium text-zinc-500">Edit and lint (schema + references + known tools/agents)</div>
              <textarea value={draft} onChange={(e) => setDraft(e.target.value)} spellCheck={false}
                className="mt-1 h-40 w-full rounded-md border border-zinc-200 bg-white p-2 font-mono text-xs outline-none focus:border-brand-500 dark:border-zinc-700 dark:bg-zinc-900" />
              {lint && (
                <div className={cx("mt-2 rounded-md px-3 py-2 text-xs", lint.valid ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300" : "bg-red-50 text-red-800 dark:bg-red-950 dark:text-red-300")}>
                  <div className="flex items-center gap-1.5 font-semibold">{lint.valid ? <CheckCircle2 className="h-3.5 w-3.5" /> : <XCircle className="h-3.5 w-3.5" />}{lint.valid ? `Valid (${lint.steps} steps)` : `Invalid (${lint.stage})`}</div>
                  {(lint.errors ?? []).map((e: string, i: number) => <div key={i} className="mt-1 font-mono">{e}</div>)}
                </div>
              )}
            </Card>
            <Card title="Run now" actions={<Button size="sm" variant="primary" onClick={run} loading={busy}><Play className="h-3.5 w-3.5" />Run</Button>}>
              <div className="mb-1 text-xs text-zinc-500">Trigger event (JSON)</div>
              <textarea value={event} onChange={(e) => setEvent(e.target.value)} spellCheck={false}
                className="h-72 w-full rounded-md border border-zinc-200 bg-white p-2 font-mono text-xs outline-none focus:border-brand-500 dark:border-zinc-700 dark:bg-zinc-900" />
              <p className="mt-2 text-[11px] text-zinc-400">Manual runs are not tainted. The same workflow started by a signed GitHub webhook is tainted, so its external writes wait for approval.</p>
            </Card>
          </div>
        )}
        {wf.loading && !wf.data && <Spinner />}
      </div>
    </div>
  );
}
