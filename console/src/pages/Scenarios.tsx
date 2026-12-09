import { Play } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { useFetch } from "../lib/hooks";
import { AgentBadge } from "../components/relay";
import { Button, ErrorNote, PageHeader, Spinner } from "../components/ui";

export default function Scenarios() {
  const { data, error, loading } = useFetch(() => api.get<any[]>("/v1/demo/scenarios"), []);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const nav = useNavigate();
  const groups = [...new Set((data ?? []).map((s) => s.group))];

  const launch = async (name: string) => {
    setBusy(name);
    setErr(null);
    try {
      const r = await api.post<any>(`/v1/demo/scenarios/${name}`);
      nav(`/runs/${r.run_id}`);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-4">
      <PageHeader title="Demo scenarios" subtitle="Each button starts a real run through the API → queue → worker → runtime path, on the included sample repositories, PRs, knowledge base and transcript. The LLM is the deterministic mock; integrations are dry-run." />
      <ErrorNote error={error ?? err} />
      {loading && !data ? <Spinner /> : groups.map((g) => (
        <section key={g}>
          <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-zinc-500">{g}</h2>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {(data ?? []).filter((s) => s.group === g).map((s) => (
              <div key={s.name} className="flex flex-col rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
                <div className="flex items-center justify-between gap-2"><AgentBadge agent={s.agent} /><span className="font-mono text-[11px] text-zinc-400">{s.name}</span></div>
                <div className="mt-2 text-sm font-semibold">{s.title}</div>
                <p className="mt-1 flex-1 text-xs leading-relaxed text-zinc-600 dark:text-zinc-400">{s.description}</p>
                <Button size="sm" variant="primary" className="mt-3 self-start" loading={busy === s.name} onClick={() => launch(s.name)} data-scenario={s.name}>
                  <Play className="h-3.5 w-3.5" />Run
                </Button>
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
