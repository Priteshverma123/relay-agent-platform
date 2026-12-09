import { ArrowLeft, CircleStop, Radio } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, streamSSE, type Run, type RunEvent } from "../lib/api";
import { fmtDur, fmtTime, runDuration, scenarioOf, triggerSummary } from "../lib/format";
import { useFetch } from "../lib/hooks";
import { ApprovalCard } from "../components/ApprovalCard";
import { AgentBadge, BudgetMeter, CodeBlock, StatusBadge, TaintBadge } from "../components/relay";
import { EventRow, Findings, GROUPS } from "../components/Timeline";
import { EVENT_META } from "../components/relay";
import { Badge, Button, Card, Empty, ErrorNote, KeyValue, PageHeader, Spinner, cx } from "../components/ui";

const TERMINAL = new Set(["succeeded", "failed", "budget_exceeded", "cancelled"]);

export default function RunDetail() {
  const { runId } = useParams();
  const run = useFetch(() => api.get<Run & Record<string, any>>(`/v1/runs/${runId}`), [runId]);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [live, setLive] = useState(false);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const reloadTimer = useRef<number | null>(null);

  useEffect(() => {
    setEvents([]);
    const ctrl = new AbortController();
    setLive(true);
    streamSSE(`/v1/runs/${runId}/stream`, (_ev, data) => {
      if (data && typeof data === "object" && "seq" in data) {
        setEvents((prev) => (prev.some((e) => e.seq === data.seq) ? prev : [...prev, data as RunEvent].sort((a, b) => a.seq - b.seq)));
        if (reloadTimer.current) window.clearTimeout(reloadTimer.current);
        reloadTimer.current = window.setTimeout(() => run.reload(true), 400);
      }
    }, ctrl.signal).catch(() => undefined).finally(() => { setLive(false); run.reload(true); });
    return () => ctrl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runId]);

  // The stream ends at run_finished; while a run waits for approval it stays open. Poll the run row too.
  useEffect(() => {
    if (run.data && TERMINAL.has(run.data.status)) return;
    const t = window.setInterval(() => run.reload(true), 3000);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run.data?.status]);

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const e of events) { const g = EVENT_META[e.type]?.group ?? "run"; c[g] = (c[g] ?? 0) + 1; }
    return c;
  }, [events]);

  if (run.loading && !run.data) return <Spinner />;
  if (run.error) return <ErrorNote error={run.error} />;
  const r = run.data!;
  const pending = (r.approvals ?? []).filter((a: any) => a.status === "pending");
  const taintSources = [...new Set(events.filter((e) => e.type === "tainted").map((e) => String(e.payload.source)))];
  const shown = events.filter((e) => !hidden.has(EVENT_META[e.type]?.group ?? "run"));

  return (
    <div className="space-y-4">
      <PageHeader
        title={<span className="flex items-center gap-2"><Link to="/runs" className="text-zinc-400 hover:text-zinc-700"><ArrowLeft className="h-4 w-4" /></Link>
          Run <span className="font-mono text-base">{r.id.slice(0, 8)}</span><AgentBadge agent={r.agent} /><StatusBadge status={r.status} />
          {r.tainted && <TaintBadge sources={taintSources} />}</span>}
        subtitle={<span>{scenarioOf(r.trigger) && <b className="mr-2 text-zinc-700 dark:text-zinc-300">{scenarioOf(r.trigger)}</b>}{triggerSummary(r.agent, r.trigger)}</span>}
        actions={<>
          <span className={cx("flex items-center gap-1.5 text-xs", live ? "text-emerald-600" : "text-zinc-400")}><Radio className={cx("h-3.5 w-3.5", live && "animate-pulse")} />{live ? "live" : "stream closed"}</span>
          {!TERMINAL.has(r.status) && <Button size="sm" variant="danger" onClick={() => api.post(`/v1/runs/${r.id}/cancel`).then(() => run.reload(true))}><CircleStop className="h-3.5 w-3.5" />Cancel</Button>}
        </>} />

      {pending.map((a: any) => <ApprovalCard key={a.id} a={{ ...a, agent: r.agent }} showRun={false} onDone={() => run.reload(true)} />)}

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Outcome r={r} />
          <Card title={<span>Event timeline <span className="ml-1 text-xs font-normal text-zinc-400">{events.length} events · append-only log, replayed then streamed live (SSE)</span></span>} pad={false}>
            <div className="flex flex-wrap gap-1.5 border-b border-zinc-100 px-3 py-2 dark:border-zinc-800">
              {GROUPS.filter((g) => counts[g.key]).map((g) => (
                <button key={g.key} onClick={() => setHidden((h) => { const n = new Set(h); if (n.has(g.key)) n.delete(g.key); else n.add(g.key); return n; })}
                  className={cx("rounded-full border px-2.5 py-0.5 text-[11px] font-medium", hidden.has(g.key) ? "border-zinc-200 text-zinc-400 line-through dark:border-zinc-700" : "border-brand-200 bg-brand-50 text-brand-700 dark:border-brand-700/40 dark:bg-brand-700/20 dark:text-brand-400")}>
                  {g.label} {counts[g.key]}
                </button>
              ))}
            </div>
            <div className="max-h-[900px] overflow-y-auto">
              {shown.map((e) => <EventRow key={e.seq} e={e} />)}
              {!events.length && <Empty title="No events yet">The run is queued; events appear here as the worker emits them.</Empty>}
            </div>
          </Card>
        </div>
        <div className="space-y-4">
          <Card title="Budget"><BudgetMeter budget={r.budget} spent={r.spent} /></Card>
          <Card title="Run">
            <KeyValue data={{
              agent: r.agent, status: r.status, started: fmtTime(r.started_at), finished: fmtTime(r.finished_at),
              duration: fmtDur(runDuration(r)), llm_calls: r.spent?.llm_calls ?? 0, tool_calls: r.spent?.tool_calls ?? 0,
              sandbox_commands: r.spent?.sandbox_commands ?? 0, tainted: r.tainted, ...(r.parent_run_id ? { parent: r.parent_run_id.slice(0, 8) } : {}),
            }} />
            {r.error && <div className="mt-3"><ErrorNote error={r.error} /></div>}
          </Card>
          {(r.outbox ?? []).length > 0 && (
            <Card title={<span>External effects <Badge>dry-run outbox</Badge></span>} pad={false}>
              <div className="divide-y divide-zinc-100 dark:divide-zinc-800">
                {r.outbox.map((o: any) => (
                  <div key={o.id} className="px-4 py-2 text-xs">
                    <div className="flex items-center gap-1.5"><Badge tone="violet">{o.integration}</Badge><span className="font-mono">{o.action}</span></div>
                    <div className="mt-0.5 truncate text-zinc-500" title={o.target}>{o.target}</div>
                    {(o.payload.text || o.payload.summary || o.payload.title) && <div className="mt-1 line-clamp-3 whitespace-pre-wrap text-zinc-700 dark:text-zinc-300">{o.payload.text ?? o.payload.summary ?? o.payload.title}</div>}
                  </div>
                ))}
              </div>
            </Card>
          )}
          {(r.approvals ?? []).filter((a: any) => a.status !== "pending").length > 0 && (
            <Card title="Approval history" pad={false}>
              <div className="divide-y divide-zinc-100 text-xs dark:divide-zinc-800">
                {r.approvals.filter((a: any) => a.status !== "pending").map((a: any) => (
                  <div key={a.id} className="px-4 py-2"><Badge tone={a.status === "approved" ? "green" : "red"}>{a.status}</Badge> <span className="font-mono">{a.kind}</span> by {a.decided_by}{a.reason ? <div className="mt-0.5 text-zinc-500">“{a.reason}”</div> : null}</div>
                ))}
              </div>
            </Card>
          )}
          {(r.children ?? []).length > 0 && (
            <Card title="Child runs" pad={false}>
              {r.children.map((c: Run) => <Link key={c.id} to={`/runs/${c.id}`} className="flex items-center gap-2 px-4 py-2 text-xs hover:bg-zinc-50 dark:hover:bg-zinc-800/40"><AgentBadge agent={c.agent} /><StatusBadge status={c.status} /><span className="font-mono">{c.id.slice(0, 8)}</span></Link>)}
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}

function Outcome({ r }: { r: Run & Record<string, any> }) {
  const o = r.outcome ?? {};
  if (!Object.keys(o).length) return null;
  if (r.agent === "review") {
    const risk = o.risk ?? {};
    return (
      <Card title={<span className="flex items-center gap-2">Review result {risk.level && <Badge tone={risk.level === "high" ? "red" : risk.level === "medium" ? "amber" : "green"}>risk {risk.level} · {risk.score}/100</Badge>}</span>} pad={false}>
        {(risk.reasons ?? []).length > 0 && <ul className="list-disc border-b border-zinc-100 px-8 py-2 text-xs text-zinc-600 dark:border-zinc-800 dark:text-zinc-400">{risk.reasons.map((x: string) => <li key={x}>{x}</li>)}</ul>}
        {(o.findings ?? []).length ? <Findings findings={o.findings} /> : <Empty title="No findings">The reviewer found nothing worth a comment.</Empty>}
        <div className="border-t border-zinc-100 px-4 py-2 text-xs text-zinc-500 dark:border-zinc-800">{o.result}</div>
      </Card>
    );
  }
  if (r.agent === "coding") {
    return (
      <Card title={<span className="flex items-center gap-2">Coding result {o.tests_passed != null && (o.tests_passed ? <Badge tone="green">tests passing</Badge> : <Badge tone="red">tests failing</Badge>)}{o.pr_url && <Badge tone="violet">draft PR (dry-run)</Badge>}</span>}>
        <div className="prose-answer text-sm"><ReactMarkdown remarkPlugins={[remarkGfm]}>{String(o.result ?? "")}</ReactMarkdown></div>
        {o.plan && <details className="mt-2 text-xs"><summary className="cursor-pointer text-zinc-500">Plan</summary><KeyValue data={o.plan} /></details>}
        {o.diff && <div className="mt-3"><div className="mb-1 text-xs font-medium text-zinc-500">Diff produced in the sandbox</div><CodeBlock code={o.diff} lang="diff" maxHeight={320} /></div>}
        {o.test_output && <details className="mt-2 text-xs"><summary className="cursor-pointer text-zinc-500">Final test output</summary><pre className="mt-1 whitespace-pre-wrap rounded bg-zinc-50 p-2 font-mono dark:bg-zinc-950">{o.test_output}</pre></details>}
      </Card>
    );
  }
  if (r.agent === "support") {
    const t = o.ticket ?? {};
    return (
      <Card title={<span className="flex items-center gap-2">Support result {t.intent && <Badge tone="blue">{t.intent}</Badge>}{o.confidence != null && <Badge tone={o.confidence >= 0.8 ? "green" : "amber"}>grounding {Number(o.confidence).toFixed(2)}</Badge>}{o.jira_key && <Badge tone="violet">{o.jira_key}</Badge>}</span>}>
        {o.reply && <div className="rounded-md border border-zinc-100 bg-zinc-50 p-3 text-sm whitespace-pre-wrap dark:border-zinc-800 dark:bg-zinc-950">{o.reply}</div>}
        <div className="mt-2 text-xs text-zinc-500">{o.result}</div>
      </Card>
    );
  }
  if (r.agent === "meetings" && o.summary && typeof o.summary === "object") {
    const m = o.summary;
    return (
      <Card title={<span className="flex items-center gap-2">Meeting notes <Badge>{(m.action_items ?? []).length} action items</Badge></span>}>
        <div className="text-sm font-semibold">{m.title}</div>
        <p className="mt-1 text-sm text-zinc-700 dark:text-zinc-300">{m.summary}</p>
        <div className="mt-3 grid gap-3 md:grid-cols-2 text-xs">
          <div><div className="mb-1 font-medium text-zinc-500">Decisions</div><ul className="list-disc space-y-1 pl-4">{(m.decisions ?? []).map((d: string) => <li key={d}>{d}</li>)}</ul></div>
          <div><div className="mb-1 font-medium text-zinc-500">Action items</div><ul className="list-disc space-y-1 pl-4">{(m.action_items ?? []).map((a: any) => <li key={a.task}>{a.task} <span className="text-zinc-500">· {a.owner}{a.due ? ` · ${a.due}` : ""}</span></li>)}</ul></div>
        </div>
        <div className="mt-2 text-xs text-zinc-500">{o.result}</div>
      </Card>
    );
  }
  if (r.agent === "workflows" && o.steps) {
    return (
      <Card title="Workflow steps" pad={false}>
        <div className="divide-y divide-zinc-100 dark:divide-zinc-800">
          {Object.entries(o.steps).map(([k, v]) => (
            <div key={k} className="px-4 py-2 text-xs"><span className="font-mono font-semibold">{k}</span><pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap text-zinc-600 dark:text-zinc-400">{typeof v === "string" ? v : JSON.stringify(v, null, 2)}</pre></div>
          ))}
        </div>
        {o.error && <div className="px-4 pb-3"><ErrorNote error={o.error} /></div>}
      </Card>
    );
  }
  return <Card title="Outcome"><div className="text-sm whitespace-pre-wrap">{String(o.result ?? JSON.stringify(o, null, 2))}</div></Card>;
}
