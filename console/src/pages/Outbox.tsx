import { Link } from "react-router-dom";
import { api, type Outbox as OutboxRow } from "../lib/api";
import { fmtAgo, shortId } from "../lib/format";
import { useFetch } from "../lib/hooks";
import { Badge, Card, Empty, ErrorNote, PageHeader, Spinner } from "../components/ui";

export default function Outbox() {
  const { data, error, loading } = useFetch(() => api.get<OutboxRow[]>("/v1/outbox?limit=200"), [], 5000);
  return (
    <div className="space-y-4">
      <PageHeader title="Outbox" subtitle="Every external side effect the agents produced. No GitHub, Slack, Jira or Notion credentials are configured, so these were recorded instead of sent (dry-run); they passed the same policy, approval and idempotency checks as a live write." />
      <ErrorNote error={error} />
      <Card pad={false}>
        {loading && !data ? <Spinner /> : (
          <div className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {(data ?? []).map((o) => (
              <div key={o.id} className="grid grid-cols-[120px_180px_1fr_110px] gap-3 px-4 py-3 text-sm">
                <div className="flex items-start gap-1.5"><Badge tone="violet">{o.integration}</Badge>{o.dry_run && <Badge>dry-run</Badge>}</div>
                <div><div className="font-mono text-xs">{o.action}</div><div className="mt-0.5 truncate text-xs text-zinc-500" title={o.target}>{o.target}</div></div>
                <div className="min-w-0">
                  <Preview o={o} />
                </div>
                <div className="text-right text-xs text-zinc-500">{o.run_id && <Link className="font-mono text-brand-600 hover:underline" to={`/runs/${o.run_id}`}>{shortId(o.run_id)}</Link>}<div>{fmtAgo(o.created_at)}</div></div>
              </div>
            ))}
            {data && !data.length && <Empty title="Nothing sent yet" />}
          </div>
        )}
      </Card>
    </div>
  );
}

function Preview({ o }: { o: OutboxRow }) {
  const p = o.payload ?? {};
  if (o.action === "create_review") {
    return <div className="text-xs"><div className="whitespace-pre-wrap text-zinc-700 dark:text-zinc-300">{String(p.body ?? "").replace(/\*\*/g, "")}</div><div className="mt-1 text-zinc-500">{p.comment_count} inline comment(s)</div></div>;
  }
  if (o.action === "commit_files") return <div className="text-xs text-zinc-600 dark:text-zinc-400">{p.message} · {(p.paths ?? []).join(", ")}</div>;
  if (o.action === "open_draft_pr") return <div className="text-xs"><div className="font-medium">{p.title}</div><div className="mt-1 line-clamp-4 whitespace-pre-wrap text-zinc-600 dark:text-zinc-400">{p.body}</div></div>;
  const text = p.text ?? p.summary ?? p.title ?? (p.to ? `→ ${p.to}` : JSON.stringify(p));
  return <div className="line-clamp-4 whitespace-pre-wrap text-xs text-zinc-700 dark:text-zinc-300">{text}</div>;
}
