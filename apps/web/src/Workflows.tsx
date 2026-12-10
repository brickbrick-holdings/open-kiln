import { useEffect, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Code2,
  GitBranch,
  List,
  Play,
  Plus,
  Save,
  ScanLine,
  X,
} from "lucide-react";
import { post, put } from "./api";
import type {
  Dataset,
  Ontology,
  Row,
  Run,
  Step,
  Workflow,
  WorkflowNode,
} from "./api";
import {
  Button,
  DeleteButton,
  Empty,
  Field,
  Form,
  Heading,
  Json,
  ResourceState,
  Tabs,
  parseValue,
  useApp,
  useResource,
} from "./ui";
import { SnapshotPane } from "./Snapshots";
import { WorkflowCanvas, autoPositions } from "./WorkflowCanvas";
import { WorkflowDatasetFields } from "./WorkflowDatasetFields";
import { WorkflowExport } from "./WorkflowExport";
import { ImpactSummary, WorkflowTriggers, type Impact } from "./WorkflowAutomation";
import {
  isLinearChain,
  moveLinearNode,
  topologicalNodes,
  withDefaultDataset,
} from "./workflowOrder";

const nodeTypes = [
  ["filter", "Filter rows"],
  ["deduplicate", "Deduplicate rows"],
  ["join", "Join a dataset"],
  ["aggregate", "Group & aggregate"],
  ["formula", "Calculate a formula"],
  ["regex", "Extract with regex"],
  ["http", "HTTP request"],
  ["write_dataset", "Write to dataset"],
  ["write_ontology", "Write to ontology"],
  ["ai_extract", "AI extract & structure"],
  ["ai_classify", "AI classify & route"],
  ["ai_enrich", "AI enrich & draft"],
];
const initialConfig = (type: string): Row =>
  ({
    filter: { column: "", operator: "eq", value: "" },
    deduplicate: { key_columns: [], keep: "first" },
    join: { dataset_id: "", left_on: "", right_on: "", how: "left" },
    aggregate: {
      group_by: [],
      aggregations: [{ column: "*", op: "count", as: "count" }],
    },
    formula: { column: "", expression: "" },
    regex: { source_column: "", pattern: "", output_column: "", group: 0 },
    http: {
      url: "",
      method: "GET",
      output_column: "response",
      body_columns: [],
    },
    write_ontology: { object_type_id: "" },
    write_dataset: { dataset_name: "", mode: "replace" },
    ai_extract: {
      source_column: "",
      prompt: "",
      output_schema: {
        type: "object",
        properties: { result: { type: "string" } },
        required: ["result"],
        additionalProperties: false,
      },
    },
    ai_classify: {
      source_column: "",
      prompt: "",
      labels: [""],
      threshold: 0.8,
    },
    ai_enrich: {
      source_column: "",
      prompt: "",
      output_schema: {
        type: "object",
        properties: { draft: { type: "string" } },
        required: ["draft"],
        additionalProperties: false,
      },
    },
  })[type] ?? {};
const blankWorkflow = (datasetId = ""): Workflow => ({
  name: "Untitled workflow",
  dataset_id: datasetId,
  nodes: [],
});
export function Workflows() {
  const { workspace, busy, perform, navigate } = useApp();
  const base = `/workspaces/${workspace.id}`;
  const flows = useResource<Workflow[]>(`${base}/workflows`);
  const datasets = useResource<Dataset[]>(`${base}/datasets`);
  const ontology = useResource<Ontology>(`${base}/ontology`);
  const [selected, setSelected] = useState("");
  const [draft, setDraft] = useState<Workflow>(blankWorkflow());
  const [dirty, setDirty] = useState(false);
  const [selectedNode, setSelectedNode] = useState("");
  const [mode, setMode] = useState("Canvas");
  const [inspectorTab, setInspectorTab] = useState("Configure");
  const [addType, setAddType] = useState("filter");
  const [prompt, setPrompt] = useState("");
  const [generated, setGenerated] = useState<Workflow | null>(null);
  const [preview, setPreview] = useState<{ steps: Step[]; rows: Row[]; impact?: Impact } | null>(
    null,
  );
  const [advanced, setAdvanced] = useState("");
  const [advancedError, setAdvancedError] = useState("");
  const [options, setOptions] = useState(false);
  const [layoutEpoch, setLayoutEpoch] = useState(0);
  const previewGeneration = useRef(0);

  function open(flow: Workflow) {
    previewGeneration.current++;
    setSelected(flow.id ?? "new");
    setDraft({ ...structuredClone(flow), nodes: topologicalNodes(flow.nodes) });
    setSelectedNode(flow.nodes[0]?.id ?? "");
    setDirty(!flow.id);
    setPreview(null);
    setAdvanced("");
    setGenerated(null);
    setInspectorTab("Configure");
    setOptions(!flow.id);
  }
  useEffect(() => {
    if (!selected && flows.data?.length) {
      const wanted = new URLSearchParams(location.search).get("workflow");
      open(flows.data.find((f) => f.id === wanted) ?? flows.data[0]);
    }
  }, [flows.data, selected]);
  useEffect(() => {
    if (!draft.dataset_id && datasets.data?.length)
      setDraft((d) => withDefaultDataset(d, datasets.data![0].id));
  }, [datasets.data, draft.dataset_id]);
  const update = (patch: Partial<Workflow>) => {
    previewGeneration.current++;
    setDraft((d) => ({
      ...d,
      ...patch,
      ...(patch.nodes ? { nodes: topologicalNodes(patch.nodes) } : {}),
    }));
    setDirty(true);
    setPreview(null);
  };
  const patchNode = (id: string, patch: Partial<WorkflowNode>) =>
    update({
      nodes: draft.nodes.map((n) => (n.id === id ? { ...n, ...patch } : n)),
    });
  const selectNode = (id: string) => {
    setSelectedNode(id);
    setInspectorTab("Configure");
  };
  const addNode = () => {
    const id = crypto.randomUUID(),
      last = draft.nodes.at(-1);
    const fresh: WorkflowNode = {
      id,
      type: addType,
      label: nodeTypes.find(([v]) => v === addType)![1],
      inputs: last ? [last.id] : [],
      config: initialConfig(addType),
    };
    update({ nodes: [...draft.nodes, fresh] });
    selectNode(id);
  };
  const definition = {
    name: draft.name,
    dataset_id: draft.dataset_id,
    nodes: draft.nodes,
    triggers: draft.triggers ?? [],
    roi: draft.roi ?? { minutes_per_record: 0, labor_hourly_usd: 0 },
  };
  const save = async () => {
    const saved = await perform(
      () =>
        draft.id
          ? put<Workflow>(`${base}/workflows/${draft.id}`, definition)
          : post<Workflow>(`${base}/workflows`, definition),
      "Workflow saved",
    );
    if (saved) {
      setDraft(saved);
      setSelected(saved.id!);
      setDirty(false);
    }
    return saved;
  };
  const execute = async () => {
    const flow = dirty || !draft.id ? await save() : draft;
    if (!flow?.id) return;
    const job = await perform(
      () => post<Run>(`${base}/workflows/${flow.id}/run`),
      "Run queued",
    );
    if (job) navigate(`/runs?run=${encodeURIComponent(job.id)}`);
  };
  const previewData = async () => {
    const generation = ++previewGeneration.current;
    const next = await perform(() =>
      post<{ steps: Step[]; rows: Row[]; impact?: Impact }>(
        `${base}/workflows/preview`,
        definition,
      ),
    );
    if (next && generation === previewGeneration.current) {
      setPreview(next);
      setInspectorTab("Output");
    }
  };
  const source = datasets.data?.find((d) => d.id === draft.dataset_id);
  const node = draft.nodes.find((n) => n.id === selectedNode);
  const history = useResource<Run[]>(
    draft.id && !dirty && !preview && inspectorTab !== "Configure"
      ? `${base}/runs`
      : null,
  );
  const recent = history.data?.find(
    (r) =>
      r.workflow_id === draft.id &&
      r.workflow_version === draft.version &&
      ["succeeded", "completed"].includes(r.status),
  );
  const recorded = useResource<Run>(
    recent ? `${base}/runs/${recent.id}` : null,
  );
  const step = (preview?.steps ?? recorded.data?.steps)?.find(
    (s) => s.node_id === selectedNode,
  );
  const columns = Array.from(
    new Set([
      ...(source?.schema
        .filter((c) => c.name !== "_lineage")
        .map((c) => c.name) ?? []),
      ...draft.nodes.flatMap((n) =>
        [
          n.config.column,
          n.config.output_column,
          ...Object.keys(n.config.output_schema?.properties ?? {}),
          ...(n.config.aggregations ?? []).map((a: Row) => a.as),
          ...(n.type === "ai_classify"
            ? ["classification", "confidence", "needs_review"]
            : []),
        ].filter(Boolean),
      ),
    ]),
  );
  const linear = isLinearChain(draft.nodes);
  const canSave =
    !!draft.name.trim() &&
    !!draft.dataset_id &&
    draft.nodes.length > 0 &&
    !busy;
  function applyDefinition() {
    try {
      const v = JSON.parse(advanced);
      if (
        typeof v.name !== "string" ||
        typeof v.dataset_id !== "string" ||
        !Array.isArray(v.nodes) ||
        (v.triggers !== undefined && (!Array.isArray(v.triggers) || v.triggers.some((t: Row | null) =>
          !t || !(t.type === "on_ingest" && typeof t.dataset_id === "string" ||
            t.type === "cron" && typeof t.schedule === "string" &&
            (t.timezone === undefined || typeof t.timezone === "string"))))) ||
        v.nodes.some(
          (n: WorkflowNode) =>
            !n ||
            typeof n.id !== "string" ||
            typeof n.type !== "string" ||
            !Array.isArray(n.inputs) ||
            !n.config ||
            typeof n.config !== "object",
        )
      )
          throw new Error("Enter a workflow name, dataset ID, valid nodes and valid triggers.");
      update({
        name: v.name,
        dataset_id: v.dataset_id,
        nodes: v.nodes,
        triggers: v.triggers ?? draft.triggers ?? [],
        roi: v.roi,
      });
      setSelectedNode(v.nodes[0]?.id ?? "");
      setAdvanced("");
    } catch (e) {
      setAdvancedError((e as Error).message);
    }
  }

  return (
    <div className="flow-studio" data-kiln-entity="workflow-studio">
      <Heading title="Workflows">
        <select
          aria-label="Saved workflow"
          data-kiln-action="select-workflow"
          value={selected}
          onChange={(e) => {
            const w = flows.data?.find((f) => f.id === e.target.value);
            if (w) open(w);
          }}
        >
          {!draft.id && <option value={selected}>{draft.name}</option>}
          {(flows.data ?? []).map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </select>
        <Button aria-label="New" data-kiln-action="new-workflow" onClick={() => open(blankWorkflow(datasets.data?.[0]?.id))}>
          <Plus size={14} /> New
        </Button>
        <Button aria-label="Save" data-kiln-action="save-workflow" onClick={() => void save()} disabled={!canSave}>
          <Save size={14} /> Save
        </Button>
        <Button
          kind="execute"
          data-kiln-action="run-workflow"
          aria-label={dirty ? "Save & run" : "Run"}
          onClick={() => void execute()}
          disabled={!canSave}
        >
          <Play size={14} /> {dirty ? "Save & run" : "Run"}
        </Button>
        <WorkflowExport workflow={draft} dirty={dirty} />
      </Heading>
      <ResourceState
        loading={flows.loading && !draft.id}
        error={flows.error || datasets.error || ontology.error}
        retry={() => {
          flows.reload();
          datasets.reload();
          ontology.reload();
        }}
      />
      <header className="flow-identity">
        <div>
          <h2>{draft.name}</h2>
          <div className="flow-byline">
            <span>{source?.name ?? "Choose an input dataset"}</span>
            <span>{draft.nodes.length} steps</span>
            <span>
              {dirty ? "Unsaved" : draft.version ? `v${draft.version}` : "New"}
            </span>
          </div>
        </div>
        <Button data-kiln-action="toggle-workflow-details" aria-label={options ? "Close details" : "Workflow details"} onClick={() => setOptions(!options)}>
          {options ? "Close details" : "Workflow details"}
        </Button>
      </header>
      {options && (
        <section className="flow-options">
          <Field label="Name">
            <input
              aria-label="Workflow name"
              data-kiln-action="set-workflow-name"
              value={draft.name}
              onChange={(e) => update({ name: e.target.value })}
            />
          </Field>
          <Field label="Input dataset">
            <select
              aria-label="Input dataset"
              data-kiln-action="set-workflow-input"
              value={draft.dataset_id}
              onChange={(e) => update({ dataset_id: e.target.value })}
            >
              <option value="">Choose dataset</option>
              {datasets.data?.map((d) => (
                <option value={d.id} key={d.id}>
                  {d.name} · {d.row_count} rows
                </option>
              ))}
            </select>
          </Field>
          <Field label="Minutes saved per record">
            <input
              type="number"
              min="0"
              step="any"
              value={definition.roi.minutes_per_record}
              onChange={(e) =>
                update({
                  roi: {
                    ...definition.roi,
                    minutes_per_record: Math.max(0, Number(e.target.value)),
                  },
                })
              }
            />
          </Field>
          <Field label="Labor cost per hour (USD)">
            <input
              type="number"
              min="0"
              step="any"
              value={definition.roi.labor_hourly_usd}
              onChange={(e) =>
                update({
                  roi: {
                    ...definition.roi,
                    labor_hourly_usd: Math.max(0, Number(e.target.value)),
                  },
                })
              }
            />
          </Field>
          {draft.id && (
            <DeleteButton
              name={draft.name}
              path={`${base}/workflows/${draft.id}`}
              onDeleted={() => open(blankWorkflow(datasets.data?.[0]?.id))}
            />
          )}
        </section>
      )}
      <div className="flow-toolbar">
        <Tabs
          items={["Canvas", "Linear steps"]}
          value={mode}
          onChange={setMode}
        />
        <div className="actions">
          {mode === "Canvas" && (
            <Button
              aria-label="Auto-layout"
              data-kiln-action="layout-workflow"
              onClick={() => {
                const points = autoPositions(draft.nodes);
                update({
                  nodes: draft.nodes.map((n) => ({
                    ...n,
                    position: points.get(n.id),
                  })),
                });
                setLayoutEpoch((v) => v + 1);
              }}
              disabled={!draft.nodes.length}
            >
              Auto-layout
            </Button>
          )}
          <Button aria-label="Preview" data-kiln-action="preview-workflow" onClick={() => void previewData()} disabled={!canSave}>
            <ScanLine size={14} /> Preview
          </Button>
          <Button
            aria-label="JSON"
            data-kiln-action="edit-workflow-json"
            onClick={() => {
              setAdvanced(JSON.stringify(definition, null, 2));
              setAdvancedError("");
            }}
          >
            <Code2 size={14} /> JSON
          </Button>
        </div>
      </div>
      {advanced && (
        <section className="flow-code">
          <div className="section-head">
            <h2>Workflow JSON</h2>
            <Button aria-label="Close" data-kiln-action="close" onClick={() => setAdvanced("")}>Close</Button>
          </div>
          <textarea
            aria-label="Workflow JSON"
            data-kiln-action="set-workflow-json"
            value={advanced}
            onChange={(e) => setAdvanced(e.target.value)}
            rows={12}
          />
          {advancedError && <p role="alert">{advancedError}</p>}
          <Button aria-label="Apply to draft" data-kiln-action="apply-to-draft" onClick={applyDefinition}>Apply to draft</Button>
        </section>
      )}
      {preview?.impact && <ImpactSummary impact={preview.impact} />}
      <div className="flow-dock">
        <section className="canvas-pane">
          <div className="flow-add">
            <select
              aria-label="Step to add"
              data-kiln-action="choose-step-type"
              value={addType}
              onChange={(e) => setAddType(e.target.value)}
            >
              {nodeTypes.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
            <Button aria-label="Add step" data-kiln-action="add-workflow-step" onClick={addNode} disabled={!draft.dataset_id}>
              <Plus size={14} /> Add step
            </Button>
          </div>
          {mode === "Canvas" ? (
            <WorkflowCanvas
              key={`${selected}:${layoutEpoch}`}
              nodes={draft.nodes}
              source={source?.name ?? "Source dataset"}
              selected={selectedNode}
              onSelect={selectNode}
              onMove={(id, position) => patchNode(id, { position })}
              onConnect={({ source: from, target: to }) => {
                const target = draft.nodes.find((n) => n.id === to);
                if (from && target && from !== to)
                  patchNode(target.id, {
                    inputs:
                      from === "__source"
                        ? []
                        : Array.from(new Set([...target.inputs, from])),
                  });
              }}
            />
          ) : (
            <div className="step-list">
              <div className="source-step">
                <DatabaseLabel name={source?.name ?? "Source dataset"} />
                <span>{source?.row_count ?? "—"} rows</span>
              </div>
              {draft.nodes.map((n, i) => (
                <div
                  key={n.id}
                  data-kiln-entity="workflow-step"
                  data-kiln-id={n.id}
                  className={`step-list-row ${selectedNode === n.id ? "selected" : ""}`}
                >
                  <button aria-label={`Configure ${n.label}`} data-kiln-action="select-workflow-step" onClick={() => selectNode(n.id)}>
                    <span className="step-number">{i + 1}</span>
                    <span>
                      <strong>{n.label}</strong>
                      <code>{n.type}</code>
                    </span>
                  </button>
                  <div>
                    <button
                      data-kiln-action="move-up"
                      className="icon-button"
                      aria-label={`Move ${n.label} up`}
                      disabled={!linear || i === 0}
                      onClick={() =>
                        update({ nodes: moveLinearNode(draft.nodes, i, -1) })
                      }
                    >
                      <ArrowUp size={14} />
                    </button>
                    <button
                      data-kiln-action="move-down"
                      className="icon-button"
                      aria-label={`Move ${n.label} down`}
                      disabled={!linear || i === draft.nodes.length - 1}
                      onClick={() =>
                        update({ nodes: moveLinearNode(draft.nodes, i, 1) })
                      }
                    >
                      <ArrowDown size={14} />
                    </button>
                  </div>
                </div>
              ))}
              {!linear && (
                <p className="field-hint">
                  Edit dependencies in the canvas to reorder this branched
                  workflow.
                </p>
              )}
            </div>
          )}
          <div className="flow-copilot">
            <Form
              onSubmit={async () => {
                const result = await perform(
                  () =>
                    post<Workflow>(`${base}/workflows/compile`, {
                      prompt,
                      dataset_id: draft.dataset_id,
                    }),
                  "Generated draft ready for review",
                );
                if (result) {
                  const generatedFlow = {
                    ...result,
                    id: undefined,
                    version: undefined,
                  };
                  if (dirty && draft.nodes.length) setGenerated(generatedFlow);
                  else {
                    open(generatedFlow);
                    setOptions(false);
                    setMode("Canvas");
                  }
                  setPrompt("");
                }
              }}
            >
              <GitBranch size={16} />
              <input
                aria-label="Copilot prompt"
                data-kiln-action="set-workflow-prompt"
                placeholder="Describe a pipeline or step…"
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                required
              />
              <Button
                aria-label="Compile"
                type="submit"
                data-kiln-action="compile-workflow"
                disabled={busy || !draft.dataset_id || !prompt.trim()}
              >
                Compile
              </Button>
            </Form>
          </div>
          {generated && (
            <div className="flow-options">
              <span>
                Replace your unsaved draft with {generated.nodes.length}{" "}
                generated steps?
              </span>
              <Button
                aria-label="Use generated steps"
                data-kiln-action="use-generated-steps"
                onClick={() => {
                  open(generated);
                  setOptions(false);
                  setMode("Canvas");
                }}
              >
                Use generated steps
              </Button>
              <Button aria-label="Keep draft" data-kiln-action="keep-draft" onClick={() => setGenerated(null)}>Keep draft</Button>
            </div>
          )}
        </section>
        <aside className="flow-inspector" aria-label="Node inspector">
          <WorkflowTriggers workflow={draft} datasets={datasets.data ?? []}
            change={triggers => update({ triggers })} />
          {node ? (
            <>
              <div className="section-head">
                <div>
                  <span className="flow-type">
                    {node.type.replaceAll("_", " ")}
                  </span>
                  <h2>{node.label}</h2>
                </div>
              </div>
              <Tabs
                items={["Configure", "Input", "Output", "Diff"]}
                value={inspectorTab}
                onChange={setInspectorTab}
              />
              {inspectorTab === "Configure" ? (
                <div className="flow-config">
                  <Field label="Step name">
                    <input
                      aria-label="Step name"
                      data-kiln-action="set-step-name"
                      value={node.label}
                      onChange={(e) =>
                        patchNode(node.id, { label: e.target.value })
                      }
                    />
                  </Field>
                  <NodeConfig
                    key={node.id}
                    node={node}
                    columns={columns}
                    datasets={datasets.data ?? []}
                    ontology={
                      ontology.data ?? {
                        object_types: [],
                        link_types: [],
                        actions: [],
                      }
                    }
                    onChange={(config) => patchNode(node.id, { config })}
                  />
                  {(node.type === "write_ontology" ||
                    (node.type === "http" &&
                      node.config.method === "POST")) && (
                    <Field label="Execution mode">
                      <select
                        value={node.execution_mode ?? "draft_review"}
                        onChange={(e) =>
                          patchNode(node.id, {
                            execution_mode: e.target.value as
                              | "draft_review"
                              | "auto",
                          })
                        }
                      >
                        <option value="draft_review">
                          Draft for human approval
                        </option>
                        <option value="auto">Apply automatically</option>
                      </select>
                    </Field>
                  )}
                  <details className="inputs-details">
                    <summary>Inputs · {node.inputs.length || "source"}</summary>
                    {draft.nodes
                      .filter((n) => n.id !== node.id)
                      .map((n) => (
                        <label className="check" key={n.id}>
                          <input
                            type="checkbox"
                            checked={node.inputs.includes(n.id)}
                            aria-label={n.label} data-kiln-action="toggle-node-input"
                            onChange={(e) =>
                              patchNode(node.id, {
                                inputs: e.target.checked
                                  ? [...node.inputs, n.id]
                                  : node.inputs.filter((id) => id !== n.id),
                              })
                            }
                          />
                          {n.label}
                        </label>
                      ))}
                  </details>
                  <Button
                    aria-label="Remove from draft"
                    data-kiln-action="remove-from-draft"
                    onClick={() => {
                      const rest = draft.nodes
                        .filter((n) => n.id !== node.id)
                        .map((n) => ({
                          ...n,
                          inputs: n.inputs.filter((id) => id !== node.id),
                        }));
                      update({ nodes: rest });
                      selectNode(rest[0]?.id ?? "");
                    }}
                  >
                    Remove from draft
                  </Button>
                </div>
              ) : step ? (
                <>
                  <div className="flow-snapshot-source">
                    {preview ? "Preview" : `Run ${recent?.id.slice(0, 10)}`}
                  </div>
                  <SnapshotPane
                    key={`${node.id}:${inspectorTab}:${preview ? "preview" : recent?.id}`}
                    step={step}
                    tab={inspectorTab}
                    endpoint={
                      !preview && recent
                        ? `${base}/runs/${recent.id}/steps`
                        : undefined
                    }
                  />
                </>
              ) : history.loading ||
                recorded.loading ||
                history.error ||
                recorded.error ? (
                <ResourceState
                  loading={history.loading || recorded.loading}
                  error={history.error || recorded.error}
                  retry={() => {
                    history.reload();
                    recorded.reload();
                  }}
                />
              ) : (
                <Empty
                  title="Preview this workflow"
                  action={
                    <Button
                      aria-label="Preview data"
                      data-kiln-action="preview-data"
                      onClick={() => void previewData()}
                      disabled={!canSave}
                    >
                      Preview data
                    </Button>
                  }
                />
              )}
            </>
          ) : (
            <Empty title="Choose or add a step" />
          )}
        </aside>
      </div>
    </div>
  );
}

function DatabaseLabel({ name }: { name: string }) {
  return (
    <strong>
      <List size={15} />
      {name}
    </strong>
  );
}
function NodeConfig({
  node,
  columns,
  datasets,
  ontology,
  onChange,
}: {
  node: WorkflowNode;
  columns: string[];
  datasets: Dataset[];
  ontology: Ontology;
  onChange: (c: Row) => void;
}) {
  const c = node.config;
  const set = (key: string, value: unknown) => onChange({ ...c, [key]: value });
  const column = (key: string, label: string, hint?: string) => (
    <Field key={key} label={label} hint={hint}>
      <input
        aria-label={label}
        data-kiln-action={`set-step-${key}`}
        list={`columns-${node.id}`}
        value={c[key] ?? ""}
        onChange={(e) => set(key, e.target.value)}
      />
    </Field>
  );
  const text = (key: string, label: string, hint?: string) => (
    <Field key={key} label={label} hint={hint}>
      <input aria-label={label} data-kiln-action={`set-step-${key}`} value={c[key] ?? ""} onChange={(e) => set(key, e.target.value)} />
    </Field>
  );
  return (
    <div className="node-config" data-kiln-entity="node-inspector" data-kiln-id={node.id}>
      <datalist id={`columns-${node.id}`}>
        {columns.map((col) => (
          <option key={col} value={col} />
        ))}
      </datalist>
      {(node.type === "deduplicate" || node.type === "write_dataset") && (
        <WorkflowDatasetFields node={node} datasets={datasets} onChange={onChange} />
      )}
      {node.type === "filter" && (
        <>
          {column("column", "Column")}
          <Field label="Keep rows where">
            <select
              value={c.operator}
              onChange={(e) => set("operator", e.target.value)}
            >
              {[
                ["eq", "equals"],
                ["ne", "does not equal"],
                ["gt", "is greater than"],
                ["gte", "is at least"],
                ["lt", "is less than"],
                ["lte", "is at most"],
                ["contains", "contains text"],
                ["is_null", "is empty"],
              ].map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </Field>
          {c.operator !== "is_null" && (
            <Field
              label="Comparison value"
              hint="Numbers, true, false and null use their typed values."
            >
              <input
                value={
                  typeof c.value === "string"
                    ? c.value
                    : JSON.stringify(c.value)
                }
                onChange={(e) => set("value", parseValue(e.target.value))}
              />
            </Field>
          )}
        </>
      )}
      {node.type === "join" && (
        <>
          <Field label="Join dataset">
            <select
              value={c.dataset_id}
              onChange={(e) => set("dataset_id", e.target.value)}
            >
              <option value="">Choose dataset</option>
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </Field>
          {column("left_on", "Input matching column")}
          <Field label="Joined matching column">
            <select
              value={c.right_on}
              onChange={(e) => set("right_on", e.target.value)}
            >
              <option value="">Choose column</option>
              {datasets
                .find((d) => d.id === c.dataset_id)
                ?.schema.map((col) => (
                  <option key={col.name}>{col.name}</option>
                ))}
            </select>
          </Field>
          <Field label="Keep rows">
            <select value={c.how} onChange={(e) => set("how", e.target.value)}>
              <option value="left">All input rows (left join)</option>
              <option value="inner">Matching rows only (inner join)</option>
            </select>
          </Field>
        </>
      )}
      {node.type === "aggregate" && (
        <>
          <Field
            label="Group by columns"
            hint="Separate multiple column names with commas. Leave empty for one total."
          >
            <input
              value={(c.group_by ?? []).join(", ")}
              onChange={(e) =>
                set(
                  "group_by",
                  e.target.value
                    .split(",")
                    .map((s) => s.trim())
                    .filter(Boolean),
                )
              }
            />
          </Field>
          <h3>Calculations</h3>
          {(c.aggregations ?? []).map((a: Row, i: number) => (
            <div className="aggregation" key={i}>
              <Field label={a.op === "count" ? "Count" : "Column"}>
                <select
                  value={a.column}
                  onChange={(e) =>
                    set(
                      "aggregations",
                      c.aggregations.map((v: Row, j: number) =>
                        i === j ? { ...v, column: e.target.value } : v,
                      ),
                    )
                  }
                >
                  <option value="">Choose column</option>
                  {a.op === "count" && <option value="*">All rows</option>}
                  {columns.map((col) => (
                    <option key={col}>{col}</option>
                  ))}
                  {a.column &&
                    !columns.includes(a.column) &&
                    a.column !== "*" && <option>{a.column}</option>}
                </select>
              </Field>
              <Field label="Operation">
                <select
                  value={a.op}
                  onChange={(e) =>
                    set(
                      "aggregations",
                      c.aggregations.map((v: Row, j: number) =>
                        i === j
                          ? {
                              ...v,
                              op: e.target.value,
                              column:
                                e.target.value === "count"
                                  ? v.column || "*"
                                  : v.column === "*"
                                    ? ""
                                    : v.column,
                            }
                          : v,
                      ),
                    )
                  }
                >
                  {["sum", "count", "avg", "min", "max"].map((o) => (
                    <option key={o}>{o}</option>
                  ))}
                </select>
              </Field>
              <Field label="Output column">
                <input
                  value={a.as}
                  onChange={(e) =>
                    set(
                      "aggregations",
                      c.aggregations.map((v: Row, j: number) =>
                        i === j ? { ...v, as: e.target.value } : v,
                      ),
                    )
                  }
                />
              </Field>
              <Button
                aria-label="Remove calculation"
                data-kiln-action="remove-calculation"
                onClick={() =>
                  set(
                    "aggregations",
                    c.aggregations.filter((_: Row, j: number) => i !== j),
                  )
                }
              >
                Remove calculation
              </Button>
            </div>
          ))}
          <Button
            aria-label="Add calculation"
            data-kiln-action="add-calculation"
            onClick={() =>
              set("aggregations", [
                ...c.aggregations,
                { column: "", op: "sum", as: "" },
              ])
            }
          >
            <Plus size={14} /> Add calculation
          </Button>
        </>
      )}
      {node.type === "formula" && (
        <>
          {text("column", "Output column")}
          <Field
            label="Expression"
            hint="Use column names, arithmetic, comparisons and boolean operations. Example: amount * 1.08"
          >
            <textarea
              rows={3}
              value={c.expression}
              onChange={(e) => set("expression", e.target.value)}
            />
          </Field>
        </>
      )}
      {node.type === "regex" && (
        <>
          {column("source_column", "Source column")}
          {text("pattern", "Regular expression", "Example: ([A-Z]{2}[0-9]+)")}
          {text("output_column", "Output column")}
          <Field label="Capture group" hint="0 returns the entire match.">
            <input
              type="number"
              min="0"
              step="1"
              value={c.group ?? 0}
              onChange={(e) => set("group", Number(e.target.value))}
            />
          </Field>
        </>
      )}
      {node.type === "http" && (
        <>
          <Field label="Request URL">
            <input
              type="url"
              value={c.url}
              onChange={(e) => set("url", e.target.value)}
              placeholder="https://…"
            />
          </Field>
          <Field label="Method">
            <select
              value={c.method}
              onChange={(e) => set("method", e.target.value)}
            >
              <option>GET</option>
              <option>POST</option>
            </select>
          </Field>
          {text("output_column", "Response column")}
          <Field
            label="Request body columns"
            hint="Comma-separated source columns. Used for POST JSON bodies."
          >
            <input
              value={(c.body_columns ?? []).join(", ")}
              onChange={(e) =>
                set(
                  "body_columns",
                  e.target.value
                    .split(",")
                    .map((s) => s.trim())
                    .filter(Boolean),
                )
              }
            />
          </Field>
          <p className="field-hint">
            External calls execute only when you run the saved workflow.
            Destinations are checked by the engine.
          </p>
        </>
      )}
      {node.type === "write_ontology" && (
        <>
          <Field label="Target object type">
            <select
              value={c.object_type_id}
              onChange={(e) => set("object_type_id", e.target.value)}
            >
              <option value="">Choose object type</option>
              {ontology.object_types.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </Field>
          <p className="field-hint">
            Writes the typed result to its mapped dataset as a versioned
            revision. Validate your property names in preview first.
          </p>
        </>
      )}
      {node.type.startsWith("ai_") && (
        <>
          {column("source_column", "Text source column")}
          <Field label="Instructions">
            <textarea
              rows={4}
              value={c.prompt}
              onChange={(e) => set("prompt", e.target.value)}
              placeholder="Describe what to extract, classify or draft…"
            />
          </Field>
          {node.type === "ai_classify" ? (
            <>
              <Field
                label="Classification labels"
                hint="One allowed label per line."
              >
                <textarea
                  rows={3}
                  value={(c.labels ?? []).join("\n")}
                  onChange={(e) => set("labels", e.target.value.split("\n"))}
                />
              </Field>
              <Field
                label="Human review threshold"
                hint="Rows below this confidence are marked needs_review."
              >
                <input
                  type="number"
                  min="0"
                  max="1"
                  step="0.01"
                  value={c.threshold}
                  onChange={(e) => set("threshold", Number(e.target.value))}
                />
              </Field>
            </>
          ) : (
            <SchemaEditor
              schema={c.output_schema}
              onChange={(s) => set("output_schema", s)}
            />
          )}
          <p className="field-hint">
            The saved provider validates structured output, caches per-row
            results and records model traces in the run.
          </p>
          {node.type === "ai_enrich" && (
            <>
              <Field label="Linked context object type (optional)">
                <select
                  value={c.context_type_id ?? ""}
                  onChange={(e) => set("context_type_id", e.target.value)}
                >
                  <option value="">No linked context</option>
                  {ontology.object_types.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </Field>
              {c.context_type_id &&
                column(
                  "context_property",
                  "Context matching property",
                  "Match the input row value to the linked object property.",
                )}
            </>
          )}
        </>
      )}
    </div>
  );
}
function SchemaEditor({
  schema,
  onChange,
}: {
  schema: Row;
  onChange: (s: Row) => void;
}) {
  const entries = Object.entries(schema?.properties ?? {}) as [string, Row][];
  const update = (i: number, name: string, type: string, required: boolean) => {
    const fields = entries.map(([key, p], j) => ({
      name: j === i ? name : key,
      type: j === i ? type : p.type,
      required: j === i ? required : (schema.required ?? []).includes(key),
    }));
    onChange({
      type: "object",
      properties: Object.fromEntries(
        fields.map((f) => [
          f.name,
          {
            type: f.type,
            ...(f.type === "array"
              ? { items: { type: "string" } }
              : f.type === "object"
                ? { properties: {}, additionalProperties: false }
                : {}),
          },
        ]),
      ),
      required: fields.filter((f) => f.required).map((f) => f.name),
      additionalProperties: false,
    });
  };
  return (
    <fieldset className="schema-editor">
      <legend>Structured output fields</legend>
      {entries.map(([key, p], i) => (
        <div className="schema-field" key={i}>
          <input
            data-kiln-action="edit-output-field-name"
            aria-label={`Output field ${i + 1} name`}
            value={key}
            onChange={(e) =>
              update(
                i,
                e.target.value,
                p.type,
                (schema.required ?? []).includes(key),
              )
            }
          />
          <select
            data-kiln-action="edit-output-field-type"
            aria-label={`Output field ${i + 1} type`}
            value={p.type}
            onChange={(e) =>
              update(
                i,
                key,
                e.target.value,
                (schema.required ?? []).includes(key),
              )
            }
          >
            {["string", "number", "integer", "boolean", "array", "object"].map(
              (t) => (
                <option key={t}>{t}</option>
              ),
            )}
          </select>
          <label className="check">
            <input
              aria-label="Required"
              data-kiln-action="edit-required"
              type="checkbox"
              checked={(schema.required ?? []).includes(key)}
              onChange={(e) => update(i, key, p.type, e.target.checked)}
            />
            Required
          </label>
          <button
            data-kiln-action="remove-output-field"
            className="icon-button"
            aria-label={`Remove output field ${key}`}
            onClick={() =>
              onChange({
                ...schema,
                properties: Object.fromEntries(
                  entries.filter((_, j) => j !== i),
                ),
                required: (schema.required ?? []).filter(
                  (n: string) => n !== key,
                ),
              })
            }
          >
            <X size={14} />
          </button>
        </div>
      ))}
      <Button
        aria-label="Add output field"
        data-kiln-action="add-output-field"
        onClick={() => {
          const name = `field_${entries.length + 1}`;
          onChange({
            ...schema,
            properties: { ...schema.properties, [name]: { type: "string" } },
            required: [...(schema.required ?? []), name],
          });
        }}
      >
        <Plus size={14} /> Add output field
      </Button>
      <Json value={schema} label="Inspect output JSON schema" />
    </fieldset>
  );
}
