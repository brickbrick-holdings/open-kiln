import type { Column, Dataset, Workflow, WorkflowTrigger } from "./api";
import { Field } from "./ui";
import "./workflow-automation.css";

export function WorkflowTriggers({ workflow, datasets, change }: {
  workflow: Workflow; datasets: Dataset[]; change: (value: WorkflowTrigger[]) => void;
}) {
  const triggers = workflow.triggers ?? [];
  const cron = triggers.find(t => t.type === "cron");
  const ingest = triggers.filter(t => t.type === "on_ingest");
  const allowed = [workflow.dataset_id, ...workflow.nodes.filter(n => n.type === "join").map(n => n.config.dataset_id)].filter(Boolean);
  const ids = [...new Set([...allowed, ...ingest.map(t => t.dataset_id)])];
  return <details className="workflow-triggers" data-kiln-entity="workflow-triggers">
    <summary aria-label="Workflow triggers" data-kiln-action="open-workflow-triggers">
      Workflow triggers <small>{triggers.length ? triggers.length + " enabled" : "Manual only"}</small>
    </summary>
    <fieldset><legend>Run when a dataset receives a revision</legend>
      {ids.length ? ids.map(id => <label key={id}><input type="checkbox"
        data-kiln-action="toggle-ingest-trigger" data-kiln-id={id}
        aria-label={`Run on revision of ${datasets.find(d => d.id === id)?.name ?? id}`}
        checked={ingest.some(t => t.dataset_id === id)}
        onChange={e => change(e.target.checked ? [...triggers, { type: "on_ingest", dataset_id: id }] :
          triggers.filter(t => t.type !== "on_ingest" || t.dataset_id !== id))} />
        {datasets.find(d => d.id === id)?.name ?? id}{!allowed.includes(id) && " (no longer an input)"}
      </label>) : <p>Choose an input dataset first.</p>}
    </fieldset>
    <label><input type="checkbox" aria-label="Run on a schedule" data-kiln-action="toggle-cron-trigger"
      checked={Boolean(cron)} onChange={e => change(e.target.checked
        ? [...ingest, { type: "cron", schedule: "daily", timezone: "UTC" }] : ingest)} /> Run on a schedule</label>
    {cron && <>
      <Field label="Interval or cron expression" hint="Choose an interval or enter a five-field cron expression.">
        <input list="kiln-cron-schedules" value={cron.schedule} data-kiln-action="set-cron-schedule"
          onChange={e => change([...ingest, { ...cron, schedule: e.target.value }])} />
      </Field>
      <datalist id="kiln-cron-schedules">{["hourly", "daily", "weekly"].map(s => <option key={s} value={s} />)}</datalist>
      <Field label="Time zone" hint="Use UTC or an IANA zone such as America/Chicago.">
        <input value={cron.timezone ?? "UTC"} data-kiln-action="set-cron-timezone"
          onChange={e => change([...ingest, { ...cron, timezone: e.target.value }])} />
      </Field>
    </>}
  </details>;
}

type Counts = { added: number; modified: number; removed: number; unchanged: number };
type Target = Counts & {
  node_id: string; name: string; kind: string; mode: string; status: string; reason?: string; requires_review: boolean;
  before_rows: number | null; after_rows: number | null; base_revision_id?: string | null;
  schema_diff: { added: Column[]; removed: Column[]; changed: {name: string; before: Column; after: Column}[] };
};
export type Impact = Counts & {
  status: "exact" | "partial" | "unavailable"; failed: number; quarantined: number;
  targets: Target[]; issues: {node_id: string; reason: string}[];
};
function describe(column: Column) {
  return [column.type, column.primary_key && "primary key", column.nullable === false && "required"].filter(Boolean).join(", ");
}
export function ImpactSummary({ impact }: { impact: Impact }) {
  if (!impact.targets.length && !impact.issues.length && !impact.quarantined && !impact.failed) return null;
  return <section className="workflow-impact" data-kiln-entity="impact-summary" aria-label="Impact summary">
    <header><h2>Impact summary</h2><strong>{impact.status} preview</strong></header>
    {impact.status !== "unavailable" && <div className="impact-counts">
      {[[`+${impact.added}`, "added"], [`~${impact.modified}`, "modified"], [`−${impact.removed}`, "removed"],
        [`!${impact.quarantined}`, "quarantined"], [`!${impact.failed}`, "failed"]].map(([n,label]) =>
          <span key={label}><b>{n}</b> {label}</span>)}
    </div>}
    {impact.issues.map((issue, index) => <p key={index}>{issue.node_id} · {issue.reason}</p>)}
    {impact.targets.map((t, i) => <details key={i}>
      <summary aria-label={`Impact on ${t.name}`} data-kiln-action="inspect-target-impact">
        {t.name} <small>{t.mode} · {t.status}{t.requires_review ? " · requires approval" : ""}</small>
      </summary>
      {t.reason && <p>{t.reason}</p>}
      {t.before_rows != null && t.after_rows != null && <p>{t.before_rows} → {t.after_rows} rows</p>}
      {t.status === "exact" && <p>+{t.added} added · ~{t.modified} modified · −{t.removed} removed · {t.unchanged} unchanged</p>}
      {t.base_revision_id && <p>Compared with revision <code>{t.base_revision_id.slice(0,12)}</code></p>}
      {(t.schema_diff?.added ?? []).map(c => <p key={"+" + c.name}>Added column <code>{c.name}</code> · {describe(c)}</p>)}
      {(t.schema_diff?.removed ?? []).map(c => <p key={"-" + c.name}>Removed column <code>{c.name}</code> · {describe(c)}</p>)}
      {(t.schema_diff?.changed ?? []).map(c => <p key={"~" + c.name}>Changed column <code>{c.name}</code> · {describe(c.before)} → {describe(c.after)}</p>)}
    </details>)}
  </section>;
}
