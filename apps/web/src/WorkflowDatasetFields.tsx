import { Plus, X } from "lucide-react";
import type { Dataset, Row, WorkflowNode } from "./api";
import { Button, Field } from "./ui";

type Props = {
  node: WorkflowNode;
  datasets: Dataset[];
  onChange: (config: Row) => void;
};

export function WorkflowDatasetFields({ node, datasets, onChange }: Props) {
  const c = node.config;
  const columnList = `columns-${node.id}`;
  const datasetList = `dataset-names-${node.id}`;
  const set = (key: string, value: unknown) => onChange({ ...c, [key]: value });
  const optional = (key: string, value: string) => {
    const next = { ...c };
    if (value) next[key] = value;
    else delete next[key];
    onChange(next);
  };
  const names = (
    <datalist id={datasetList}>
      {datasets.map((d) => <option key={d.id} value={d.name} />)}
    </datalist>
  );

  if (node.type === "write_dataset") {
    return (
      <>
        {names}
        <Field label="Output dataset" hint="Choose an existing dataset or enter a new name.">
          <input aria-label="Output dataset" data-kiln-action="set-output-dataset"
            list={datasetList} value={c.dataset_name ?? c.name ?? ""}
            onChange={(e) => {
              const next: Row = { ...c, dataset_name: e.target.value };
              delete next.name;
              onChange(next);
            }} />
        </Field>
        <Field label="Write mode">
          <select aria-label="Write mode" data-kiln-action="set-dataset-write-mode"
            value={c.mode ?? "replace"} onChange={(e) => set("mode", e.target.value)}>
            <option value="replace">Replace rows</option>
            <option value="append">Append rows</option>
            <option value="upsert">Upsert by primary key</option>
          </select>
        </Field>
        <Field label="Primary key" hint={c.mode === "upsert" ? "Upsert matches existing rows by this key or the dataset’s saved primary key." : undefined}>
          <input aria-label="Primary key" data-kiln-action="set-dataset-primary-key" list={columnList}
            value={c.primary_key ?? ""} onChange={(e) => optional("primary_key", e.target.value)} />
        </Field>
      </>
    );
  }

  const keys: string[] = c.key_columns?.length ? c.key_columns : [""];
  return (
    <>
      {names}
      <fieldset className="schema-editor">
        <legend>Key columns</legend>
        {keys.map((key, i) => (
          <div className="actions" key={i}>
            <input aria-label={`Key column ${i + 1}`} data-kiln-action="set-dedup-key-column"
              list={columnList} value={key} placeholder="Choose a column"
              onChange={(e) => set("key_columns", keys.map((v, j) => j === i ? e.target.value : v))} />
            {keys.length > 1 && (
              <button type="button" className="icon-button"
                aria-label={`Remove key column ${i + 1}`} data-kiln-action="remove-dedup-key-column"
                onClick={() => set("key_columns", keys.filter((_, j) => i !== j))}>
                <X size={14} />
              </button>
            )}
          </div>
        ))}
        <Button aria-label="Add key column" data-kiln-action="add-dedup-key-column" onClick={() => set("key_columns", [...keys, ""])}>
          <Plus size={14} /> Add key column
        </Button>
      </fieldset>
      <Field label="Keep row">
        <select aria-label="Keep row" data-kiln-action="set-dedup-keep" value={c.keep ?? "first"}
          onChange={(e) => {
            const next: Row = { ...c, keep: e.target.value };
            if (next.keep !== "latest_by_column") {
              delete next.latest_by_column;
              delete next.order_column;
            }
            onChange(next);
          }}>
          <option value="first">First in group</option>
          <option value="last">Last in group</option>
          <option value="latest_by_column">Latest by column</option>
        </select>
      </Field>
      {c.keep === "latest_by_column" && (
        <Field label="Order column">
          <input aria-label="Order column" data-kiln-action="set-dedup-order-column" list={columnList}
            value={c.latest_by_column ?? c.order_column ?? ""}
            onChange={(e) => {
              const next: Row = { ...c, latest_by_column: e.target.value };
              delete next.order_column;
              onChange(next);
            }} />
        </Field>
      )}
      <Field label="Quarantine dataset (optional)" hint="Save duplicate and missing-key rows here for inspection.">
        <input aria-label="Quarantine dataset" data-kiln-action="set-dedup-quarantine" list={datasetList}
          value={c.quarantine_dataset_name ?? ""} onChange={(e) => optional("quarantine_dataset_name", e.target.value)} />
      </Field>
    </>
  );
}
