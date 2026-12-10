import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Background, Controls, ReactFlow } from "@xyflow/react";
import { ArrowRight, Boxes, Link2, Plus, Search, X } from "lucide-react";
import { post, put, valueText } from "./api";
import type { Dataset, Ontology, ObjectType, Property, Row } from "./api";
import {
  Button,
  Collection,
  DataTable,
  DeleteButton,
  Dialog,
  Empty,
  Field,
  Form,
  Heading,
  Json,
  ResourceState,
  Section,
  Tabs,
  parseValue,
  useApp,
  useResource,
} from "./ui";
import { inferredPropertyType } from "./fieldTypes";

const propertyTypes = ["string", "integer", "number", "boolean", "date"];
export function OntologyPage() {
  const { workspace } = useApp();
  const base = "/workspaces/" + workspace.id;
  const ontology = useResource<Ontology>(base + "/ontology"),
    datasets = useResource<Dataset[]>(base + "/datasets");
  const params = new URLSearchParams(location.search);
  const [selected, setSelected] = useState(() => params.get("type") || "");
  const [mode, setMode] = useState("Explorer"),
    [tab, setTab] = useState(() =>
      params.has("action") ? "Actions" : "Objects",
    );
  const [editor, setEditor] = useState<
    "type" | "edit" | "link" | "action" | null
  >(params.get("create") === "type" ? "type" : null);
  const [search, setSearch] = useState(""),
    [query, setQuery] = useState(""),
    [record, setRecord] = useState<Row | null>(null);
  const types = ontology.data?.object_types ?? [],
    type = types.find((t) => t.id === selected);
  useEffect(() => {
    if (ontology.data && !types.some((t) => t.id === selected))
      setSelected(types[0]?.id || "");
  }, [ontology.data, types, selected]);
  useEffect(() => {
    const timer = setTimeout(() => setQuery(search), 200);
    return () => clearTimeout(timer);
  }, [search]);
  const objects = useResource<{ rows: Row[]; total: number }>(
    selected
      ? base +
          "/objects/" +
          selected +
          "?q=" +
          encodeURIComponent(query) +
          "&limit=100"
      : null,
  );
  useEffect(() => {
    if (record && type && objects.data) {
      const fresh = objects.data.rows.find(
        (r) =>
          valueText(r[type.primary_key]) ===
          valueText(record[type.primary_key]),
      );
      if (fresh !== record) setRecord(fresh ?? null);
    }
  }, [objects.data, type, record]);
  const links = ontology.data?.link_types ?? [],
    actions = (ontology.data?.actions ?? []).filter(
      (a) => a.object_type_id === selected,
    );
  const relevant = links.filter(
    (l) => l.source_type_id === selected || l.target_type_id === selected,
  );
  const graphNodes = useMemo(
    () =>
      types.map((t, i) => ({
        id: t.id,
        position: { x: (i % 3) * 240, y: Math.floor(i / 3) * 130 },
        data: { label: t.name + " · " + t.properties.length + " properties" },
        className: t.id === selected ? "selected-type" : "",
      })),
    [types, selected],
  );
  const graphEdges = useMemo(
    () =>
      links.map((l) => ({
        id: l.id,
        source: l.source_type_id,
        target: l.target_type_id,
        label: l.name + " (" + l.cardinality + ")",
        type: "smoothstep",
      })),
    [links],
  );
  function choose(id: string) {
    setSelected(id);
    setRecord(null);
    setSearch("");
  }
  return (
    <>
      <Heading title="Ontology">
        <Tabs
          items={["Explorer", "Schema Graph"]}
          value={mode}
          onChange={(v) => {
            setMode(v);
            setRecord(null);
          }}
        />
        <Button aria-label="Relationship" data-kiln-action="relationship" onClick={() => setEditor("link")} disabled={!types.length}>
          <Link2 size={14} />
          Relationship
        </Button>
        <Button
          aria-label="Object type"
          data-kiln-action="object-type"
          onClick={() => setEditor("type")}
          disabled={!datasets.data?.length}
        >
          <Plus size={14} /> Object type
        </Button>
      </Heading>
      <div
        className={
          "module-layout ontology-deck " + (record && type ? "inspecting" : "")
        }
      >
        <Collection
          title="Object types"
          items={types.map((t) => ({
            id: t.id,
            name: t.name,
            detail: t.properties.length + " properties · v" + t.version,
          }))}
          selected={selected}
          onSelect={choose}
          empty="No object types"
        >
          <ResourceState
            loading={ontology.loading}
            error={ontology.error}
            retry={ontology.reload}
          />
        </Collection>
        <div className="module-content">
          {mode === "Schema Graph" && types.length ? (
            <div className="graph ontology-graph">
              <ReactFlow
                nodes={graphNodes}
                edges={graphEdges}
                fitView
                minZoom={0.3}
                onNodeClick={(_, node) => {
                  choose(node.id);
                  setMode("Explorer");
                  setTab("Objects");
                }}
                nodesDraggable={false}
                nodesConnectable={false}
                proOptions={{ hideAttribution: true }}
              >
                <Background color="#d5d5cd" gap={20} />
                <Controls showInteractive={false} />
              </ReactFlow>
            </div>
          ) : type ? (
            <>
              <div className="dataset-title">
                <Boxes size={17} />
                <h2>{type.name}</h2>
                <code>v{type.version}</code>
                <div className="actions">
                  <Button aria-label="Edit mapping" data-kiln-action="edit-mapping" onClick={() => setEditor("edit")}>
                    Edit mapping
                  </Button>
                  <DeleteButton
                    path={base + "/ontology/types/" + type.id}
                    name={type.name}
                    onDeleted={() => setRecord(null)}
                  />
                </div>
              </div>
              <div className="metadata-strip">
                <span>
                  Dataset{" "}
                  <code>
                    {datasets.data?.find((d) => d.id === type.dataset_id)
                      ?.name || type.dataset_id}
                  </code>
                </span>
                <span>
                  Identity <code>{type.primary_key}</code>
                </span>
              </div>
              <Tabs
                items={["Objects", "Properties", "Relationships", "Actions"]}
                value={tab}
                onChange={(v) => {
                  setTab(v);
                  setRecord(null);
                }}
              />
              {tab === "Objects" && (
                <>
                  <div className="table-toolbar">
                    <label className="search-input">
                      <Search size={14} />
                      <input
                        data-kiln-action="edit-search-objects"
                        aria-label="Search objects"
                        value={search}
                        placeholder={"Find " + type.name + "…"}
                        onChange={(e) => setSearch(e.target.value)}
                      />
                    </label>
                    <span>
                      {objects.data
                        ? Math.min(objects.data.total, 100) +
                          " of " +
                          objects.data.total +
                          " objects"
                        : "…"}
                    </span>
                  </div>
                  <ResourceState
                    loading={objects.loading}
                    error={objects.error}
                    retry={objects.reload}
                  />
                  {objects.data && (
                    <DataTable rows={objects.data.rows} onRow={setRecord} />
                  )}
                </>
              )}
              {tab === "Properties" && (
                <div className="table-region">
                  <table>
                    <thead>
                      <tr data-kiln-entity="table-header" aria-label="Property headings">
                        <th>Property</th>
                        <th>Source column</th>
                        <th>Type</th>
                        <th>Required</th>
                      </tr>
                    </thead>
                    <tbody>
                      {type.properties.map((p) => (
                        <tr key={p.name} data-kiln-entity="property" data-kiln-id={p.name}
                          aria-label={`Property ${p.name}`}>
                          <td>{p.name}</td>
                          <td>{p.source_column}</td>
                          <td>{p.type}</td>
                          <td>{p.required ? "Yes" : "No"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {tab === "Relationships" && (
                <div className="relationship-list">
                  {relevant.map((l) => (
                    <div key={l.id}>
                      <strong>{l.name}</strong>
                      <p>
                        {types.find((t) => t.id === l.source_type_id)?.name}{" "}
                        <code>{l.source_property}</code>
                        <ArrowRight size={13} />
                        {
                          types.find((t) => t.id === l.target_type_id)?.name
                        }{" "}
                        <code>{l.target_property}</code>
                      </p>
                      <span className="mono">
                        {l.cardinality} · {l.match}
                      </span>
                      <DeleteButton
                        path={base + "/ontology/links/" + l.id}
                        name={l.name}
                      />
                    </div>
                  ))}
                  {!relevant.length && (
                    <Empty
                      title="No relationships"
                      action={
                        <Button aria-label="Define relationship" data-kiln-action="define-relationship" onClick={() => setEditor("link")}>
                          Define relationship
                        </Button>
                      }
                    />
                  )}
                </div>
              )}
              {tab === "Actions" && (
                <div className="padded">
                  <Button aria-label="Define action" data-kiln-action="define-action" onClick={() => setEditor("action")}>
                    <Plus size={14} /> Define action
                  </Button>
                  {actions.map((a) => (
                    <div
                      className={
                        "definition-row " +
                        (a.id === params.get("action")
                          ? "target-definition"
                          : "")
                      }
                      key={a.id}
                    >
                      <div>
                        <strong>{a.name}</strong>
                        <span>
                          {a.kind} ·{" "}
                          {a.execution_mode === "auto"
                            ? "Automatic"
                            : "Draft review"}
                        </span>
                      </div>
                      <Json value={a.config} label="Configuration" />
                      <DeleteButton
                        path={base + "/ontology/actions/" + a.id}
                        name={a.name}
                      />
                    </div>
                  ))}
                  {!actions.length && <Empty title="No actions defined" />}
                </div>
              )}
            </>
          ) : (
            <Empty
              title="No object types"
              action={
                <Button
                  aria-label="Map a dataset"
                  data-kiln-action="map-a-dataset"
                  onClick={() => setEditor("type")}
                  disabled={!datasets.data?.length}
                >
                  Map a dataset
                </Button>
              }
            />
          )}
        </div>
        {record && type && (
          <ObjectInspector
            base={base}
            type={type}
            record={record}
            actions={actions}
            onClose={() => setRecord(null)}
          />
        )}
      </div>
      {editor && (
        <Dialog
          title={
            editor === "type"
              ? "Create object type"
              : editor === "edit"
                ? "Edit object mapping"
                : editor === "link"
                  ? "Define relationship"
                  : "Define action"
          }
          onClose={() => setEditor(null)}
        >
          {editor === "type" || editor === "edit" ? (
            <TypeEditor
              base={base}
              datasets={datasets.data ?? []}
              initial={editor === "edit" ? type : undefined}
              onSaved={(id) => {
                choose(id);
                setEditor(null);
              }}
              onClose={() => setEditor(null)}
            />
          ) : editor === "link" ? (
            <LinkEditor
              base={base}
              types={types}
              onClose={() => setEditor(null)}
            />
          ) : (
            <ActionEditor
              base={base}
              type={type}
              onClose={() => setEditor(null)}
            />
          )}
        </Dialog>
      )}
    </>
  );
}
function TypeEditor({
  base,
  datasets,
  initial,
  onClose,
  onSaved,
}: {
  base: string;
  datasets: Dataset[];
  initial?: ObjectType;
  onClose: () => void;
  onSaved: (id: string) => void;
}) {
  const { busy, perform } = useApp();
  const [name, setName] = useState(initial?.name ?? "");
  const [datasetId, setDatasetId] = useState(
    initial?.dataset_id ?? datasets[0]?.id ?? "",
  );
  const [primaryKey, setPrimaryKey] = useState(
    initial?.primary_key ?? datasets[0]?.primary_key ?? "",
  );
  const [properties, setProperties] = useState<Property[]>(
    initial?.properties ??
      (datasets[0]?.schema ?? [])
        .filter((c) => c.name !== "_lineage")
        .map((c) => ({
          name: c.name,
          source_column: c.name,
          type: inferredPropertyType(c.type),
          required: !c.nullable,
        })),
  );
  const dataset = datasets.find((d) => d.id === datasetId);
  const patch = (index: number, value: Partial<Property>) =>
    setProperties((ps) =>
      ps.map((p, i) => (i === index ? { ...p, ...value } : p)),
    );
  const save = async () => {
    const body = {
      name,
      dataset_id: datasetId,
      primary_key: primaryKey,
      properties,
    };
    const result = await perform(
      () =>
        initial
          ? put<ObjectType>(`${base}/ontology/types/${initial.id}`, body)
          : post<ObjectType>(`${base}/ontology/types`, body),
      "Object type saved",
    );
    if (result) onSaved(result.id);
  };
  return (
    <Section
      title={initial ? "Edit object mapping" : "Create an object type"}
      className="editor-section"
      actions={
        <button
          data-kiln-action="close-object-form"
          className="icon-button"
          aria-label="Close object form"
          onClick={onClose}
        >
          <X size={18} />
        </button>
      }
    >
      <Form onSubmit={() => void save()}>
        <div className="form-grid">
          <Field label="Object type name">
            <input
              placeholder="Invoice"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          </Field>
          <Field label="Source dataset">
            <select
              value={datasetId}
              required
              onChange={(e) => {
                const d = datasets.find((d) => d.id === e.target.value);
                setDatasetId(e.target.value);
                setPrimaryKey(d?.primary_key ?? "");
                setProperties(
                  (d?.schema ?? [])
                    .filter((c) => c.name !== "_lineage")
                    .map((c) => ({
                      name: c.name,
                      source_column: c.name,
                      type: inferredPropertyType(c.type),
                      required: !c.nullable,
                    })),
                );
              }}
            >
              <option value="">Choose dataset</option>
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </Field>
          <Field
            label="Identity property"
            hint="Choose the mapped property with a unique, stable value for each object."
          >
            <select
              value={primaryKey}
              required
              onChange={(e) => setPrimaryKey(e.target.value)}
            >
              <option value="">Choose primary key</option>
              {properties.map((p, i) => (
                <option key={i} value={p.name}>
                  {p.name}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <div className="mapping-heading">
          <h3>Property mapping</h3>
          <span className="muted">Source column → named property</span>
        </div>
        <div className="mapping-grid mapping-labels">
          <span>Source column</span>
          <span>Property name</span>
          <span>Type</span>
          <span>Required</span>
          <span />
        </div>
        {properties.map((p, i) => (
          <div className="mapping-grid" key={i}>
            <select
              data-kiln-action="edit-property-source-column"
              aria-label={`Property ${i + 1} source column`}
              value={p.source_column}
              onChange={(e) => patch(i, { source_column: e.target.value })}
              required
            >
              <option value="">Choose column</option>
              {dataset?.schema
                .filter((c) => c.name !== "_lineage")
                .map((c) => (
                  <option key={c.name}>{c.name}</option>
                ))}
            </select>
            <input
              data-kiln-action="edit-property-name"
              aria-label={`Property ${i + 1} name`}
              value={p.name}
              onChange={(e) => {
                if (primaryKey === p.name) setPrimaryKey(e.target.value);
                patch(i, { name: e.target.value });
              }}
              required
            />
            <select
              data-kiln-action="edit-property-type"
              aria-label={`Property ${i + 1} type`}
              value={p.type}
              onChange={(e) => patch(i, { type: e.target.value })}
            >
              {propertyTypes.map((t) => (
                <option key={t}>{t}</option>
              ))}
            </select>
            <label className="check">
              <input
                data-kiln-action="edit-property-required"
                type="checkbox"
                aria-label={`Property ${i + 1} required`}
                checked={!!p.required}
                onChange={(e) => patch(i, { required: e.target.checked })}
              />
              <span className="mobile-label">Required</span>
            </label>
            <button
              data-kiln-action="remove-property"
              className="icon-button"
              aria-label={`Remove property ${p.name}`}
              type="button"
              onClick={() =>
                setProperties((ps) => ps.filter((_, j) => i !== j))
              }
            >
              <X size={15} />
            </button>
          </div>
        ))}
        <Button
          aria-label="Add property"
          data-kiln-action="add-property"
          onClick={() =>
            setProperties((ps) => [
              ...ps,
              { name: "", source_column: "", type: "string", required: false },
            ])
          }
        >
          <Plus size={14} /> Add property
        </Button>
        <div className="form-footer">
          <Button aria-label="Cancel" data-kiln-action="cancel" onClick={onClose}>Cancel</Button>
          <Button
            aria-label="Save object type"
            data-kiln-action="save-object-type"
            type="submit"
            disabled={busy || !datasetId || !properties.length}
          >
            Save object type
          </Button>
        </div>
      </Form>
    </Section>
  );
}
function LinkEditor({
  base,
  types,
  onClose,
}: {
  base: string;
  types: ObjectType[];
  onClose: () => void;
}) {
  const { busy, perform } = useApp();
  const [draft, setDraft] = useState<Row>({
    name: "",
    source_type_id: types[0]?.id ?? "",
    target_type_id: types[1]?.id ?? types[0]?.id ?? "",
    source_property: "",
    target_property: "",
    cardinality: "1:N",
    match: "exact",
    threshold: 0.85,
  });
  const set = (k: string, v: unknown) => setDraft((d) => ({ ...d, [k]: v }));
  return (
    <Section
      title="Define a relationship"
      className="editor-section"
      actions={
        <button
          data-kiln-action="close-relationship-form"
          className="icon-button"
          aria-label="Close relationship form"
          onClick={onClose}
        >
          <X size={18} />
        </button>
      }
    >
      <Form
        onSubmit={async () => {
          const result = await perform(
            () => post(`${base}/ontology/links`, draft),
            "Relationship saved",
          );
          if (result) onClose();
        }}
      >
        <div className="form-grid">
          <Field label="Relationship name" wide>
            <input
              value={draft.name}
              onChange={(e) => set("name", e.target.value)}
              placeholder="Client has invoices"
              required
            />
          </Field>
          {(["source", "target"] as const).map((side) => (
            <div className="form-stack" key={side}>
              <Field label={`${side === "source" ? "From" : "To"} object type`}>
                <select
                  value={draft[`${side}_type_id`]}
                  onChange={(e) => {
                    set(`${side}_type_id`, e.target.value);
                    set(`${side}_property`, "");
                  }}
                >
                  {types.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label={`${side === "source" ? "From" : "To"} property`}>
                <select
                  required
                  value={draft[`${side}_property`]}
                  onChange={(e) => set(`${side}_property`, e.target.value)}
                >
                  <option value="">Choose matching property</option>
                  {types
                    .find((t) => t.id === draft[`${side}_type_id`])
                    ?.properties.map((p) => (
                      <option key={p.name}>{p.name}</option>
                    ))}
                </select>
              </Field>
            </div>
          ))}
          <Field label="Cardinality">
            <select
              value={draft.cardinality}
              onChange={(e) => set("cardinality", e.target.value)}
            >
              <option value="1:1">One to one</option>
              <option value="1:N">One to many</option>
              <option value="M:N">Many to many</option>
            </select>
          </Field>
          <Field label="Matching rule">
            <select
              value={draft.match}
              onChange={(e) => set("match", e.target.value)}
            >
              <option value="exact">Exact value</option>
              <option value="fuzzy">Fuzzy text similarity</option>
            </select>
          </Field>
          {draft.match === "fuzzy" && (
            <Field
              label="Similarity threshold"
              hint="0 to 1. Higher values require closer text matches."
            >
              <input
                type="number"
                min="0"
                max="1"
                step="0.01"
                value={draft.threshold}
                onChange={(e) => set("threshold", Number(e.target.value))}
              />
            </Field>
          )}
        </div>
        <div className="form-footer">
          <Button aria-label="Cancel" data-kiln-action="cancel" onClick={onClose}>Cancel</Button>
          <Button aria-label="Save relationship" data-kiln-action="save-relationship" type="submit" disabled={busy}>
            Save relationship
          </Button>
        </div>
      </Form>
    </Section>
  );
}
function ActionEditor({
  base,
  type,
  onClose,
}: {
  base: string;
  type?: ObjectType;
  onClose: () => void;
}) {
  const { busy, perform } = useApp();
  const workflows = useResource<Row[]>(`${base}/workflows`);
  const [name, setName] = useState("");
  const [kind, setKind] = useState("update");
  const [allowed, setAllowed] = useState<string[]>([]);
  const [url, setUrl] = useState("");
  const [workflowId, setWorkflowId] = useState("");
  const [executionMode, setExecutionMode] = useState("draft_review");
  if (!type) return null;
  const save = async () => {
    const config =
      kind === "update"
        ? { allowed_properties: allowed }
        : kind === "webhook"
          ? { url }
          : { workflow_id: workflowId };
    const result = await perform(
      () =>
        post(`${base}/ontology/actions`, {
          name,
          object_type_id: type.id,
          kind,
          config,
          execution_mode: executionMode,
        }),
      "Action saved",
    );
    if (result) onClose();
  };
  return (
    <Section
      title={`Define an action for ${type.name}`}
      className="editor-section"
      actions={
        <button
          data-kiln-action="close-action-form"
          className="icon-button"
          aria-label="Close action form"
          onClick={onClose}
        >
          <X size={18} />
        </button>
      }
    >
      <Form onSubmit={() => void save()}>
        <div className="form-grid">
          <Field label="Action name">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Mark reviewed"
              required
            />
          </Field>
          <Field label="Action behavior">
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="update">Update object properties</option>
              <option value="webhook">Send webhook</option>
              <option value="workflow">Run workflow</option>
            </select>
          </Field>
          <Field label="Execution">
            <select
              value={executionMode}
              onChange={(e) => setExecutionMode(e.target.value)}
            >
              <option value="draft_review">Draft for human approval</option>
              <option value="auto">Apply immediately</option>
            </select>
          </Field>
          {kind === "update" && (
            <fieldset className="wide">
              <legend>Properties operators can update</legend>
              {type.properties
                .filter((p) => p.name !== type.primary_key)
                .map((p) => (
                  <label className="check" key={p.name}>
                    <input
                      type="checkbox"
                      checked={allowed.includes(p.name)}
                      data-kiln-action="toggle-editable-property"
                      aria-label={p.name}
                      onChange={(e) =>
                        setAllowed((ps) =>
                          e.target.checked
                            ? [...ps, p.name]
                            : ps.filter((v) => v !== p.name),
                        )
                      }
                    />
                    {p.name}
                    <code>{p.type}</code>
                  </label>
                ))}
            </fieldset>
          )}
          {kind === "webhook" && (
            <Field label="Webhook URL" wide>
              <input
                type="url"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://…"
                required
              />
            </Field>
          )}
          {kind === "workflow" && (
            <Field label="Workflow" wide>
              <select
                value={workflowId}
                onChange={(e) => setWorkflowId(e.target.value)}
                required
              >
                <option value="">Choose workflow</option>
                {workflows.data?.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
              </select>
            </Field>
          )}
        </div>
        <div className="form-footer">
          <Button aria-label="Cancel" data-kiln-action="cancel" onClick={onClose}>Cancel</Button>
          <Button
            aria-label="Save action"
            data-kiln-action="save-action"
            type="submit"
            disabled={busy || (kind === "update" && !allowed.length)}
          >
            Save action
          </Button>
        </div>
      </Form>
    </Section>
  );
}
export function ObjectInspector({
  base,
  type: initialType,
  record: initialRecord,
  actions: initialActions,
  onClose,
}: {
  base: string;
  type: ObjectType;
  record: Row;
  actions: Row[];
  onClose: () => void;
}) {
  const [trail, setTrail] = useState<{ type: ObjectType; record: Row }[]>([]);
  const defs = useResource<Ontology>(trail.length ? base + "/ontology" : null);
  const type = trail.at(-1)?.type ?? initialType,
    record = trail.at(-1)?.record ?? initialRecord;
  const actions = trail.length
    ? (defs.data?.actions ?? []).filter((a) => a.object_type_id === type.id)
    : initialActions;
  useEffect(() => {
    setTrail([]);
  }, [initialType.id, initialRecord[initialType.primary_key]]);
  const panelRef = useRef<HTMLElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const { busy, perform } = useApp();
  const id = valueText(record[type.primary_key]);
  const links = useResource<Row[]>(
    `${base}/objects/${type.id}/${encodeURIComponent(id)}/links`,
  );
  const [actionId, setActionId] = useState("");
  const [params, setParams] = useState<Row>({});
  const [receipt, setReceipt] = useState<Row | null>(null);
  const action = actions.find((a) => a.id === actionId);
  useLayoutEffect(() => {
    const active = document.activeElement;
    if (active instanceof HTMLElement && !panelRef.current?.contains(active))
      returnFocusRef.current = active;
    closeRef.current?.focus({ preventScroll: true });
    panelRef.current?.scrollIntoView({ block: "start", behavior: "auto" });
  }, [id, type.id]);
  useEffect(
    () => () => {
      if (returnFocusRef.current?.isConnected) returnFocusRef.current.focus();
    },
    [],
  );
  useEffect(() => {
    setActionId("");
    setParams({});
    setReceipt(null);
  }, [type.id, id]);
  useEffect(() => {
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [onClose]);
  const execute = async () => {
    const result = await perform(
      () =>
        post(`${base}/actions/${actionId}/execute`, {
          record_id: id,
          parameters: params,
        }),
      "Action recorded",
    );
    if (result) setReceipt(result);
  };
  return (
    <aside
      className="object-inspector"
      ref={panelRef}
      aria-label={`${type.name} record ${id}`}
    >
      {trail.length > 0 && (
        <Button aria-label={`Back to ${trail.at(-2)?.type.name ?? initialType.name}`}
          data-kiln-action="back-to-object" onClick={() => setTrail((path) => path.slice(0, -1))}>
          ← Back to {trail.at(-2)?.type.name ?? initialType.name}
        </Button>
      )}
      <div className="section-head">
        <div>
          <h2>{type.name}</h2>
          <code>{id}</code>
        </div>
        <button
          data-kiln-action="close-object-inspector"
          className="icon-button"
          ref={closeRef}
          aria-label="Close object inspector"
          onClick={onClose}
        >
          <X size={18} />
        </button>
      </div>
      <dl className="record-fields">
        {Object.entries(record)
          .filter(([k]) => k !== "_lineage")
          .map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{valueText(v)}</dd>
            </div>
          ))}
      </dl>
      <Section title="Linked objects">
        <ResourceState
          loading={links.loading}
          error={links.error}
          retry={links.reload}
        />
        {links.data?.map((group, i) => (
          <details key={i} open>
            <summary>
              {group.link_type.name} · {group.rows.length}{" "}
              {group.object_type.name}
            </summary>
            <DataTable
              rows={group.rows}
              onRow={(row) =>
                setTrail((path) => [
                  ...path,
                  { record: row, type: group.object_type },
                ])
              }
            />
          </details>
        ))}
        {links.data?.length === 0 && (
          <p className="muted">No relationships match this object.</p>
        )}
      </Section>
      <Section title="Run an action">
        {actions.length ? (
          <Form onSubmit={() => void execute()}>
            <Field label="Action">
              <select
                value={actionId}
                onChange={(e) => {
                  const a = actions.find((v) => v.id === e.target.value);
                  setActionId(e.target.value);
                  setParams(
                    Object.fromEntries(
                      (a?.config.allowed_properties ?? []).map((p: string) => [
                        p,
                        record[p] ?? "",
                      ]),
                    ),
                  );
                }}
              >
                <option value="">Choose action</option>
                {actions.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            </Field>
            {action?.kind === "update" &&
              (action.config.allowed_properties as string[]).map((p) => {
                const prop = type.properties.find((v) => v.name === p);
                return (
                  <Field label={p} key={p}>
                    {prop?.type === "boolean" ? (
                      <select
                        value={String(params[p])}
                        onChange={(e) =>
                          setParams((v) => ({
                            ...v,
                            [p]: e.target.value === "true",
                          }))
                        }
                      >
                        <option value="false">False</option>
                        <option value="true">True</option>
                      </select>
                    ) : (
                      <input
                        value={params[p] ?? ""}
                        type={
                          ["number", "integer"].includes(prop?.type ?? "")
                            ? "number"
                            : prop?.type === "date"
                              ? "date"
                              : "text"
                        }
                        onChange={(e) =>
                          setParams((v) => ({
                            ...v,
                            [p]: ["number", "integer"].includes(
                              prop?.type ?? "",
                            )
                              ? parseValue(e.target.value)
                              : e.target.value,
                          }))
                        }
                      />
                    )}
                  </Field>
                );
              })}
            {action && (
              <p className="field-hint">
                {action.execution_mode === "auto"
                  ? "Applies immediately and records an audit receipt."
                  : "Requires human approval in Apps → Review queue."}
              </p>
            )}
            <Button type="submit" kind="execute" disabled={busy || !actionId}
              aria-label={action?.execution_mode === "auto" ? "Execute action" : "Submit draft"}
              data-kiln-action="submit-object-action">
              {action?.execution_mode === "auto"
                ? "Execute action"
                : "Submit draft"}
            </Button>
          </Form>
        ) : (
          <p className="muted">
            Define an action in the Actions tab to operate on this record.
          </p>
        )}
        {receipt && <Json value={receipt} label="Action audit receipt" />}
      </Section>
      <Json value={record._lineage ?? []} label="Row lineage" />
    </aside>
  );
}
