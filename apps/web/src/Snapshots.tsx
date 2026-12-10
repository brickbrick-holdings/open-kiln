import { useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import type { Row, Step } from "./api";
import {
  Button,
  DataTable,
  Empty,
  Json,
  ResourceState,
  Status,
  Tabs,
  useResource,
} from "./ui";

type Page = { rows: Row[]; total: number; offset: number; limit: number };
const pageSize = 50;
const snapshotTabs = ["Input", "Output", "Diff", "AI traces", "Errors"];

function canonical(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonical);
  if (typeof value === "object" && value !== null)
    return Object.fromEntries(
      Object.entries(value)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([k, v]) => [k, canonical(v)]),
    );
  return value;
}

function previewDiff(before: Row[], after: Row[]) {
  const key = (row: Row) =>
    JSON.stringify(
      canonical(
        Object.fromEntries(
          Object.entries(row).filter(([name]) => name !== "_lineage"),
        ),
      ),
    );
  function difference(left: Row[], right: Row[], change: string) {
    const counts = new Map<string, number>();
    for (const row of right)
      counts.set(key(row), (counts.get(key(row)) ?? 0) + 1);
    return left.flatMap((row) => {
      const id = key(row),
        remaining = counts.get(id) ?? 0;
      if (!remaining) return [{ change, row }];
      counts.set(id, remaining - 1);
      return [];
    });
  }
  return [
    ...difference(before, after, "input_only"),
    ...difference(after, before, "output_only"),
  ];
}

export function SnapshotPane({
  step,
  tab,
  endpoint,
}: {
  step: Step;
  tab: string;
  endpoint?: string;
}) {
  const [offset, setOffset] = useState(0);
  const side = tab === "AI traces" ? "ai_calls" : tab.toLowerCase();
  const path =
    endpoint && tab !== "Errors"
      ? `${endpoint}/${encodeURIComponent(step.node_id)}?side=${side}&limit=${pageSize}&offset=${offset}`
      : null;
  const response = useResource<Page>(path);
  if (tab === "Errors")
    return (
      <div className="snapshot-error">
        {step.error ? (
          <>
            <strong>{step.error}</strong>
            <pre>{step.traceback}</pre>
          </>
        ) : (
          <span>No recorded error.</span>
        )}
      </div>
    );
  const local = endpoint
    ? []
    : tab === "AI traces"
      ? (step.ai_calls ?? [])
      : tab === "Diff"
        ? previewDiff(step.input ?? [], step.output ?? [])
        : tab === "Input"
          ? (step.input ?? [])
          : (step.output ?? []);
  const rows: Row[] = endpoint
    ? (response.data?.rows ?? [])
    : local.slice(offset, offset + pageSize);
  const total = endpoint ? response.data?.total : local.length;

  return (
    <div className="snapshot-pane">
      {tab === "Diff" && (
        <Json label="Schema changes" value={step.schema_diff ?? {}} />
      )}
      <ResourceState
        loading={!!endpoint && response.loading}
        error={response.error}
        retry={response.reload}
      />
      {total !== undefined && (
        <>
          <div className="page-controls">
            <span>
              {total
                ? `${offset + 1}–${Math.min(offset + rows.length, total)} of ${total.toLocaleString()}`
                : "0"}{" "}
              {tab === "AI traces"
                ? "calls"
                : tab === "Diff"
                  ? "changes"
                  : "rows"}
            </span>
            <Button
              aria-label="Previous page"
              data-kiln-action="previous-page"
              title="Previous page"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - pageSize))}
            >
              <ChevronLeft size={14} />
            </Button>
            <Button
              aria-label="Next page"
              data-kiln-action="next-page"
              title="Next page"
              disabled={offset + pageSize >= total}
              onClick={() => setOffset(offset + pageSize)}
            >
              <ChevronRight size={14} />
            </Button>
          </div>
          {rows.length ? (
            tab === "AI traces" ? (
              rows.map((call, i) => (
                <details className="model-trace" key={i}>
                  <summary>
                    Call {offset + i + 1} · {call.model || "Model"}{" "}
                    {call.cache_hit && <span className="count">Cached</span>}
                  </summary>
                  <pre>{JSON.stringify(call, null, 2)}</pre>
                </details>
              ))
            ) : tab === "Diff" ? (
              <div className="row-changes">
                {rows.map((change, i) => (
                  <details key={offset + i}>
                    <summary>
                      <code>
                        {change.change === "input_only"
                          ? "− Input only"
                          : "+ Output only"}
                      </code>{" "}
                      {Object.entries(change.row ?? {})
                        .filter(([key]) => key !== "_lineage")
                        .slice(0, 2)
                        .map(([k, v]) => `${k}: ${String(v)}`)
                        .join(" · ")}
                    </summary>
                    <pre>{JSON.stringify(change.row, null, 2)}</pre>
                  </details>
                ))}
              </div>
            ) : (
              <DataTable rows={rows} label={`${step.label} ${tab}`} />
            )
          ) : (
            <div className="inline-empty">
              {tab === "Diff"
                ? "The snapshots match."
                : tab === "AI traces"
                  ? "No AI calls in this step."
                  : "No rows in this snapshot."}
            </div>
          )}
        </>
      )}
    </div>
  );
}

export function StepResults({
  steps,
  endpoint,
}: {
  steps: Step[];
  endpoint?: string;
}) {
  const [selected, setSelected] = useState("");
  const [tab, setTab] = useState("Output");
  const step = steps.find((s) => s.node_id === selected) ?? steps[0];
  if (!step) return <Empty title="No step results yet" />;
  return (
    <section className="step-results">
      <h3 className="flow-section-title">Execution timeline</h3>
      <div className="snapshot-steps" aria-label="Run steps">
        {steps.map((s, i) => (
          <button
            key={s.node_id}
            data-kiln-entity="run-step" data-kiln-id={s.node_id}
            aria-label={s.label} data-kiln-action="inspect-run-step"
            className={s.node_id === step.node_id ? "selected" : ""}
            onClick={() => setSelected(s.node_id)}
          >
            <span className="step-number">{i + 1}</span>
            <strong>{s.label}</strong>
            <Status value={s.status} />
            <code>
              {s.input_count} → {s.output_count} rows
            </code>
            <code>{s.duration_ms?.toFixed(1) ?? "—"} ms</code>
          </button>
        ))}
      </div>
      <div className="snapshot-header">
        <h3>{step.label}</h3>
        <code>{step.type}</code>
      </div>
      <Tabs items={snapshotTabs} value={tab} onChange={setTab} />
      <SnapshotPane
        key={`${endpoint}:${step.node_id}:${tab}`}
        step={step}
        tab={tab}
        endpoint={endpoint}
      />
    </section>
  );
}
