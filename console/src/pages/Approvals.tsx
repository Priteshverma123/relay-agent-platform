import { useState } from "react";
import { api, type Approval } from "../lib/api";
import { useFetch } from "../lib/hooks";
import { ApprovalCard } from "../components/ApprovalCard";
import { Card, Empty, ErrorNote, PageHeader, Spinner, Tabs } from "../components/ui";

export default function Approvals() {
  const [tab, setTab] = useState<"pending" | "all">("pending");
  const { data, error, loading, reload } = useFetch(() => api.get<Approval[]>(`/v1/approvals?status=${tab}`), [tab], 4000);
  const list = (data ?? []).filter((a) => tab === "pending" || a.status !== "pending");

  return (
    <div className="space-y-4">
      <PageHeader title="Approvals" subtitle="Human-in-the-loop gate. Policy decisions of 'approve', stuck agents and explicit workflow steps wait here. With Slack configured the same requests are also posted with buttons; without it, this inbox is the channel."
        actions={<Tabs value={tab} onChange={setTab} items={[{ value: "pending", label: "Pending" }, { value: "all", label: "History" }]} />} />
      <ErrorNote error={error} />
      {loading && !data ? <Spinner /> : list.length ? (
        <div className="space-y-3">{list.map((a) => <ApprovalCard key={a.id} a={a} onDone={() => reload(true)} />)}</div>
      ) : (
        <Card><Empty title={tab === "pending" ? "Nothing is waiting for you" : "No decisions yet"}>Runs that need a human (tainted writes, risky commands, low-confidence answers, stuck agents) appear here.</Empty></Card>
      )}
    </div>
  );
}
