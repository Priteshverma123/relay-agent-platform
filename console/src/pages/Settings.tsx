import { useApp } from "../App";
import { api } from "../lib/api";
import { fmtAgo } from "../lib/format";
import { useFetch } from "../lib/hooks";
import { WarnNote } from "../components/relay";
import { Badge, Card, CopyButton, ErrorNote, KeyValue, PageHeader, Spinner, Table } from "../components/ui";

export default function Settings() {
  const { session } = useApp();
  const info = useFetch(() => api.get<any>("/v1/system/info"), []);
  const audit = useFetch(() => api.get<any[]>("/v1/audit?limit=40"), []);
  if (info.loading && !info.data) return <Spinner />;
  const d = info.data ?? {};
  const sb = d.sandbox ?? {};

  return (
    <div className="space-y-4">
      <PageHeader title="Settings" subtitle="What this deployment is connected to. Configuration comes from RELAY_* environment variables." />
      <ErrorNote error={info.error} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="LLM backend">
          <KeyValue data={{ gateway_url: d.llm?.gateway_url, mode: d.llm?.mode, reachable: d.llm?.reachable }} />
          {d.llm?.mode === "mock" && <div className="mt-3"><WarnNote>Agents run on Relay's deterministic mock LLM: rule-based behaviour behind the OpenAI-compatible protocol, no keys, no spend. Set <code>RELAY_GATEWAY_URL</code> to the Atlas gateway (or any OpenAI-compatible endpoint with routes fast/answer/deep/judge) to use real models.</WarnNote></div>}
        </Card>
        <Card title="Integrations">
          <div className="space-y-1.5 text-sm">
            {Object.entries(d.integrations ?? {}).map(([k, v]) => (
              <div key={k} className="flex items-center justify-between"><span className="font-mono text-xs">{k}</span><Badge tone={String(v).startsWith("live") || v === "atlas" ? "green" : "gray"}>{String(v)}</Badge></div>
            ))}
          </div>
          <p className="mt-3 text-xs text-zinc-500">Without credentials, GitHub reads come from the bundled demo fixtures and every write lands in the Outbox. Approvals that would be posted to Slack are answered in the Approvals inbox.</p>
        </Card>
        <Card title="Sandbox">
          {sb.error ? <ErrorNote error={sb.error} /> : (
            <>
              <KeyValue data={{ image: sb.image, runtime: sb.runtime, docker_runtimes: (sb.runtimes ?? []).join(", "), gvisor_available: sb.gvisor_available, network: sb.network, egress_proxy: sb.egress_proxy, worker_started: fmtAgo(d.worker?.started_at) }} />
              {sb.gvisor_available === false && <div className="mt-3"><WarnNote>gVisor (<code>runsc</code>) is not installed on this Docker host, so sandboxes use the default runc runtime. The other layers still apply: no credentials, non-root, read-only rootfs, cap_drop ALL, resource limits, and an internal network whose only exit is the allowlisting proxy.</WarnNote></div>}
            </>
          )}
        </Card>
        <Card title="Access">
          <KeyValue data={{ tenant: session.tenantId ?? "from key", demo_mode: d.demo_mode, embeddings: d.embeddings, version: d.version }} />
          <div className="mt-3 flex items-center gap-2 text-xs"><span className="text-zinc-500">API key</span><code className="rounded bg-zinc-100 px-1.5 py-0.5 dark:bg-zinc-800">{session.apiKey.slice(0, 4)}…{session.apiKey.slice(-3)}</code><CopyButton text={session.apiKey} /></div>
        </Card>
      </div>
      <Card title="Audit log" pad={false}>
        <Table head={["When", "Actor", "Action", "Target"]}>
          {(audit.data ?? []).map((a, i) => (
            <tr key={i}><td className="px-3 py-1.5 text-xs text-zinc-500">{fmtAgo(a.ts)}</td><td className="px-3 py-1.5 font-mono text-xs">{a.actor}</td>
              <td className="px-3 py-1.5 font-mono text-xs">{a.action}</td><td className="max-w-[380px] truncate px-3 py-1.5 font-mono text-xs text-zinc-500">{a.target}</td></tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}
