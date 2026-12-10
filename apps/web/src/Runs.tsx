import { useEffect, useState } from "react";
import { Download, RotateCcw, Square } from "lucide-react";
import { apiText, date, post, short } from "./api";
import type { Row, Run } from "./api";
import {
  Button,
  Collection,
  DataTable,
  Empty,
  Field,
  Heading,
  ResourceState,
  Status,
  Tabs,
  useApp,
  useResource,
} from "./ui";
import { StepResults } from "./Snapshots";

const active = (status?: string) => status === "queued" || status === "running";

function duration(run: Run) {
  if (!run.started_at || !run.finished_at)
    return active(run.status) ? "In progress" : "—";
  const ms = Date.parse(run.finished_at) - Date.parse(run.started_at);
  return Number.isFinite(ms)
    ? ms < 1000
      ? `${ms} ms`
      : `${(ms / 1000).toFixed(1)} s`
    : "—";
}

function RoiReceipt({ base }: { base: string }) {
  const { busy, perform } = useApp();
  const [month, setMonth] = useState(new Date().toISOString().slice(0, 7));
  const path = `${base}/roi-summary?month=${encodeURIComponent(month)}`;
  const summary = useResource<Row>(month ? path : null);
  const exportFile = async (format: "markdown" | "csv") => {
    const body = await perform(() => apiText(`${path}&format=${format}`));
    if (body === undefined) return;
    const url = URL.createObjectURL(
      new Blob([body], {
        type:
          format === "markdown"
            ? "text/markdown;charset=utf-8"
            : "text/csv;charset=utf-8",
      }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = `open-kiln-roi-${month}.${format === "markdown" ? "md" : "csv"}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const data = summary.data;
  return (
    <section className="roi-receipt">
      <header>
        <div>
          <h2>Monthly ROI receipt</h2>
          <Field label="Reporting month">
            <input
              type="month"
              value={month}
              onChange={(e) => setMonth(e.target.value)}
              required
            />
          </Field>
        </div>
        <div className="actions">
          <Button
            aria-label="Markdown"
            data-kiln-action="markdown"
            disabled={busy || !data}
            onClick={() => void exportFile("markdown")}
          >
            <Download size={14} /> Markdown
          </Button>
          <Button
            aria-label="CSV"
            data-kiln-action="csv"
            disabled={busy || !data}
            onClick={() => void exportFile("csv")}
          >
            <Download size={14} /> CSV
          </Button>
        </div>
      </header>
      <ResourceState
        loading={summary.loading}
        error={summary.error}
        retry={summary.reload}
      />
      {data && (
        <dl>
          {[
            ["Workflow runs", data.runs],
            ["Records processed", data.records_processed],
            ["AI extractions", data.ai_extractions],
            ["AI classifications", data.ai_classifications],
            ["Review exceptions", data.exceptions_flagged],
            [
              "AI cache hit rate",
              `${((data.cache_hit_rate ?? 0) * 100).toFixed(1)}%`,
            ],
            [
              "Estimated minutes saved",
              Number(data.minutes_saved).toLocaleString(),
            ],
            [
              "Estimated labor savings",
              new Intl.NumberFormat(undefined, {
                style: "currency",
                currency: "USD",
              }).format(data.labor_dollars_saved),
            ],
          ].map(([k, v]) => (
            <div key={String(k)}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}

export function Runs() {
  const { workspace, busy, perform } = useApp();
  const base = `/workspaces/${workspace.id}`;
  const runs = useResource<Run[]>(`${base}/runs`);
  const workflows = useResource<Row[]>(`${base}/workflows`);
  const [selected, setSelected] = useState(
    new URLSearchParams(location.search).get("run") ?? "",
  );
  const [tab, setTab] = useState("Runs");
  const [fresh, setFresh] = useState(false);
  const [status, setStatus] = useState("all");
  const detail = useResource<Run>(
    selected && tab === "Runs" ? `${base}/runs/${selected}` : null,
  );
  const audit = useResource<Row[]>(tab === "Audit" ? `${base}/audit` : null);
  const pending = Boolean(
    runs.data?.some((r) => active(r.status)) || active(detail.data?.status),
  );
  useEffect(() => {
    if (!pending) return;
    const id = window.setTimeout(() => {
      runs.reload();
      detail.reload();
    }, 1200);
    return () => window.clearTimeout(id);
  }, [pending, runs.data, detail.data]);
  useEffect(() => {
    if (!selected && runs.data?.length) setSelected(runs.data[0].id);
  }, [selected, runs.data]);
  const select = (id: string) => {
    setSelected(id);
    setFresh(false);
  };
  const run = detail.data;
  const title = (r: Run) =>
    r.workflow_name ??
    workflows.data?.find((w) => w.id === r.workflow_id)?.name ??
    short(r.workflow_id);
  const visible = (runs.data ?? []).filter(
    (r) =>
      status === "all" ||
      r.status === status ||
      (status === "succeeded" && r.status === "completed"),
  );
  return (
    <>
      <Heading title="Runs">
        <Tabs
          items={["Runs", "Audit", "ROI Receipt"]}
          value={tab}
          onChange={setTab}
        />
      </Heading>
      {tab === "ROI Receipt" ? (
        <RoiReceipt base={base} />
      ) : tab === "Audit" ? (
        <section className="audit-content">
          <ResourceState
            loading={audit.loading}
            error={audit.error}
            retry={audit.reload}
          />
          {audit.data && (
            <DataTable rows={audit.data} label="Workspace audit log" />
          )}
        </section>
      ) : (
        <div className="module-layout runs-workbench">
          <Collection
            title="Run history"
            selected={selected}
            onSelect={select}
            empty="No runs match this filter."
            items={visible.map((r) => ({
              id: r.id,
              name: title(r),
              detail: (
                <>
                  <Status value={r.status} />
                  <span>
                    {duration(r)} · {r.token_count ?? "—"} tokens ·{" "}
                    {r.cache_hit_count ?? "—"} cache hits
                  </span>
                  <time>{date(r.started_at ?? r.created_at)}</time>
                </>
              ),
            }))}
          >
            <label className="collection-filter">
              <span>Status</span>
              <select
                value={status}
                aria-label="Run status" data-kiln-action="filter-run-status"
                onChange={(e) => setStatus(e.target.value)}
              >
                {[
                  "all",
                  "queued",
                  "running",
                  "succeeded",
                  "failed",
                  "cancelled",
                ].map((v) => (
                  <option key={v} value={v}>
                    {v === "all" ? "All runs" : v}
                  </option>
                ))}
              </select>
            </label>
            <ResourceState
              loading={runs.loading}
              error={runs.error}
              retry={runs.reload}
            />
          </Collection>
          <section className="module-content">
            <ResourceState
              loading={detail.loading}
              error={detail.error}
              retry={detail.reload}
            />
            {run ? (
              <>
                <div className="dataset-title">
                  <h2>{title(run)}</h2>
                  <Status value={run.status} />
                </div>
                <div className="run-facts">
                  {[
                    ["Run", run.id],
                    ["Workflow version", run.workflow_version],
                    ["Trigger", run.trigger_source ?? "manual"],
                    ["Input revision", short(run.input_revision_id)],
                    ["Started", date(run.started_at)],
                    ["Duration", duration(run)],
                    ...(run.replayed_from
                      ? [["Replayed from", short(run.replayed_from)]]
                      : []),
                  ].map(([label, value]) => (
                    <div key={label}>
                      <span>{label}</span>
                      <code>{value ?? "—"}</code>
                    </div>
                  ))}
                </div>
                <div className="flow-actions">
                  {active(run.status) ? (
                    <Button
                      aria-label="Cancel run"
                      data-kiln-action="cancel-run"
                      disabled={busy}
                      onClick={() =>
                        void perform(
                          () => post(`${base}/runs/${run.id}/cancel`),
                          "Cancellation requested",
                        )
                      }
                    >
                      <Square size={14} /> Cancel run
                    </Button>
                  ) : (
                    <>
                      <label className="check">
                        <input
                          aria-label="Repeat external calls"
                          data-kiln-action="edit-repeat-external-calls"
                          type="checkbox"
                          checked={fresh}
                          onChange={(e) => setFresh(e.target.checked)}
                        />
                        Repeat external calls
                      </label>
                      <Button
                        aria-label="Replay run"
                        data-kiln-action="replay-run"
                        disabled={busy}
                        onClick={async () => {
                          const next = await perform(
                            () =>
                              post<Run>(`${base}/runs/${run.id}/replay`, {
                                fresh,
                              }),
                            "Replay queued",
                          );
                          if (next) select(next.id);
                        }}
                      >
                        <RotateCcw size={14} /> Replay run
                      </Button>
                    </>
                  )}
                </div>
                {run.error && (
                  <div className="run-error" role="alert">
                    {run.error}
                  </div>
                )}
                <StepResults
                  key={run.id}
                  steps={run.steps ?? []}
                  endpoint={`${base}/runs/${run.id}/steps`}
                />
              </>
            ) : (
              !detail.loading &&
              !detail.error && <Empty title="Choose a workflow run" />
            )}
          </section>
        </div>
      )}
    </>
  );
}
