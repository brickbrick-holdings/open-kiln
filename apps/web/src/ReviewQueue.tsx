import { useState } from "react";
import { Check, X } from "lucide-react";
import type { Row } from "./api";
import { date, post } from "./api";
import {
  Button,
  DataTable,
  Empty,
  Tabs,
  useApp,
  useResource,
  ResourceState,
} from "./ui";

export function ReviewQueue({ base }: { base: string }) {
  const { busy, perform } = useApp();
  const [status, setStatus] = useState("Pending");
  const reviews = useResource<Row[]>(
    `${base}/reviews?status=${status.toLowerCase()}`,
  );
  const [expanded, setExpanded] = useState("");
  const decide = async (id: string, approve: boolean) => {
    const saved = await perform(
      () => post(`${base}/reviews/${id}/${approve ? "approve" : "reject"}`),
      approve ? "Draft approved" : "Draft rejected",
    );
    if (saved) setExpanded("");
  };
  return (
    <section className="human-review">
      <div className="dataset-title">
        <h2>Draft review</h2>
        <span className="count">{reviews.data?.length ?? "—"}</span>
      </div>
      <Tabs
        items={["Pending", "Approved", "Rejected", "Failed"]}
        value={status}
        onChange={(v) => {
          setStatus(v);
          setExpanded("");
        }}
      />
      <ResourceState
        loading={reviews.loading}
        error={reviews.error}
        retry={reviews.reload}
      />
      {reviews.data?.length === 0 && (
        <Empty title={`No ${status.toLowerCase()} drafts`} />
      )}
      {reviews.data?.map((item) => (
        <article key={item.id} data-kiln-entity="review" data-kiln-id={item.id}>
          <div className="draft-line">
            <button
              className="draft-label"
              aria-label={item.label}
              data-kiln-action="toggle-review"
              aria-expanded={expanded === item.id}
              onClick={() => setExpanded(expanded === item.id ? "" : item.id)}
            >
              <strong>{item.label}</strong>
              <span>
                {item.kind} · {item.record_count} records ·{" "}
                {date(item.created_at)}
              </span>
            </button>
            {item.status === "pending" && (
              <div className="actions">
                <Button
                  aria-label="Reject"
                  data-kiln-action="reject"
                  disabled={busy}
                  onClick={() => void decide(item.id, false)}
                >
                  <X size={14} /> Reject
                </Button>
                <Button
                  aria-label="Approve"
                  data-kiln-action="approve"
                  kind="execute"
                  disabled={busy}
                  onClick={() => void decide(item.id, true)}
                >
                  <Check size={14} /> Approve
                </Button>
              </div>
            )}
          </div>
          {expanded === item.id && (
            <div className="draft-preview">
              {item.preview?.length ? (
                <DataTable rows={item.preview} label="Draft preview" />
              ) : (
                <span>No preview rows.</span>
              )}
              {item.error && <p role="alert">{item.error}</p>}
            </div>
          )}
        </article>
      ))}
    </section>
  );
}
