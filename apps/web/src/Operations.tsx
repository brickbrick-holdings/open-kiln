import { useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  Check,
  ExternalLink,
  Plus,
  Save,
  Settings2,
  X,
} from "lucide-react";
import {
  api,
  post,
  put,
  setSessionConnection,
  getApiOrigin,
  valueText,
} from "./api";
import type { ObjectType, Ontology, Row } from "./api";
import {
  Button,
  Collection,
  DataTable,
  Dialog,
  Empty,
  Field,
  Form,
  Heading,
  ResourceState,
  Section,
  DeleteButton,
  parseValue,
  useApp,
  useResource,
} from "./ui";
import { ObjectInspector } from "./Ontology";
import { ReviewQueue } from "./ReviewQueue";
import "./flow-workbench.css";
export { Runs } from "./Runs";
export { StepResults } from "./Snapshots";

export function OperatorApps() {
  const { workspace } = useApp();
  const base = `/workspaces/${workspace.id}`;
  const views = useResource<Row[]>(`${base}/views`);
  const ontology = useResource<Ontology>(`${base}/ontology`);
  const [selected, setSelected] = useState(
    new URLSearchParams(location.search).get("view") ?? "review",
  );
  const [editing, setEditing] = useState(false);
  const [record, setRecord] = useState<Row | null>(null);
  useEffect(() => {
    if (
      selected !== "review" &&
      views.data &&
      !views.data.some((v) => v.id === selected)
    )
      setSelected("review");
  }, [views.data, selected]);
  const view = views.data?.find((v) => v.id === selected);
  const rows = useResource<{ rows: Row[]; total: number }>(
    view ? `${base}/views/${selected}/rows` : null,
  );
  const type = ontology.data?.object_types.find(
    (t) => t.id === view?.object_type_id,
  );
  const actions =
    ontology.data?.actions.filter((a) => a.object_type_id === type?.id) ?? [];
  useEffect(() => {
    if (record && type && rows.data) {
      const refreshed = rows.data.rows.find(
        (row) =>
          valueText(row[type.primary_key]) ===
          valueText(record[type.primary_key]),
      );
      if (refreshed !== record) setRecord(refreshed ?? null);
    }
  }, [rows.data, type, record]);
  const grouped = useMemo(() => {
    const groups = new Map<string, Row[]>();
    for (const row of rows.data?.rows ?? []) {
      const key = valueText(row[view?.config.group_by ?? ""]);
      const group = groups.get(key);
      if (group) group.push(row);
      else groups.set(key, [row]);
    }
    return [...groups.entries()];
  }, [rows.data, view]);
  return (
    <>
      <Heading title="Apps">
        <Button aria-label="Create view" data-kiln-action="create-view" onClick={() => setEditing((v) => !v)}>
          <Plus size={15} /> Create view
        </Button>
      </Heading>
      {editing && (
        <ViewEditor
          base={base}
          types={ontology.data?.object_types ?? []}
          onClose={() => setEditing(false)}
          onSaved={(id) => {
            setSelected(id);
            setEditing(false);
          }}
        />
      )}
      <div
        className={`module-layout ontology-deck ${record && type ? "inspecting" : ""}`}
      >
        <Collection
          title="Views"
          items={[
            { id: "review", name: "Draft review", detail: "Approval queue" },
            ...(views.data ?? []).map((v) => ({
              id: v.id,
              name: v.name,
              detail: (
                <>
                  {v.kind} ·{" "}
                  {ontology.data?.object_types.find(
                    (t) => t.id === v.object_type_id,
                  )?.name ?? "Object type"}
                </>
              ),
            })),
          ]}
          selected={selected}
          onSelect={(id) => {
            setSelected(id);
            setRecord(null);
          }}
          empty="Create an operational table, board or review queue."
        >
          <ResourceState
            loading={views.loading}
            error={views.error}
            retry={views.reload}
          />
        </Collection>
        <div className="module-content">
          {selected === "review" ? (
            <ReviewQueue base={base} />
          ) : view ? (
            <>
              <div className="dataset-title">
                <h2>{view.name}</h2>
                <span className="mono">{view.kind}</span>
                <span className="count">{rows.data?.total ?? "—"} objects</span>
                <DeleteButton
                  path={`${base}/views/${selected}`}
                  name={view.name}
                  onDeleted={() => setSelected("review")}
                />
              </div>
              <div className="metadata-strip">
                <span>
                  Object type <strong>{type?.name ?? "—"}</strong>
                </span>
                <span>
                  Actions <strong>{actions.length}</strong>
                </span>
                {view.kind === "board" && (
                  <span>
                    Grouped by <code>{view.config.group_by}</code>
                  </span>
                )}
                {view.kind === "review" && (
                  <span>
                    Review flag{" "}
                    <code>{view.config.review_column ?? "needs_review"}</code>
                  </span>
                )}
              </div>
              <ResourceState
                loading={rows.loading}
                error={rows.error}
                retry={rows.reload}
              />
              {rows.data &&
                (view.kind === "board" ? (
                  <div
                    className="board"
                    role="region"
                    aria-label={view.name}
                    tabIndex={0}
                  >
                    {grouped.map(([group, items]) => (
                      <section className="board-column" key={group}>
                        <h3>
                          {group}
                          <span className="count">{items.length}</span>
                        </h3>
                        {items.map((row, i) => (
                          <button
                            className="board-record"
                            data-kiln-entity="board-record" data-kiln-action="open-record"
                            aria-label={`Open record ${valueText(row[type?.primary_key ?? "id"] ?? Object.values(row)[0])}`}
                            key={i}
                            onClick={() => setRecord(row)}
                          >
                            <strong>
                              {valueText(
                                row[type?.primary_key ?? "id"] ??
                                  Object.values(row)[0],
                              )}
                            </strong>
                            {Object.entries(row)
                              .filter(
                                ([k]) =>
                                  k !== "_lineage" &&
                                  k !== view.config.group_by &&
                                  k !== type?.primary_key,
                              )
                              .slice(0, 3)
                              .map(([k, v]) => (
                                <span key={k}>
                                  <small>{k}</small>
                                  {valueText(v)}
                                </span>
                              ))}
                            <span className="record-open">
                              Open record <ArrowRight size={13} />
                            </span>
                          </button>
                        ))}
                      </section>
                    ))}
                    {!rows.data.rows.length && (
                      <Empty title="No objects in this board">
                        Check the view filters and source object type.
                      </Empty>
                    )}
                  </div>
                ) : view.kind === "review" ? (
                  <div className="review-queue">
                    {rows.data.rows.length ? (
                      <>
                        <DataTable
                          rows={rows.data.rows}
                          onRow={setRecord}
                          label="Human review queue"
                        />
                      </>
                    ) : (
                      <Empty title="No objects need review">
                        This queue reflects the saved review flag and filters.
                      </Empty>
                    )}
                  </div>
                ) : (
                  <DataTable rows={rows.data.rows} onRow={setRecord} />
                ))}
            </>
          ) : (
            <Empty
              title="Build a view for daily operations"
              action={
                <Button
                  aria-label="Create view"
                  data-kiln-action="create-view"
                  onClick={() => setEditing(true)}
                  disabled={!ontology.data?.object_types.length}
                >
                  Create view
                </Button>
              }
            >
              Choose an object type and create a table, grouped board or human
              review queue.
            </Empty>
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
    </>
  );
}
function ViewEditor({
  base,
  types,
  onClose,
  onSaved,
}: {
  base: string;
  types: ObjectType[];
  onClose: () => void;
  onSaved: (id: string) => void;
}) {
  const { busy, perform } = useApp();
  const [name, setName] = useState("");
  const [typeId, setTypeId] = useState(types[0]?.id ?? "");
  const [kind, setKind] = useState("table");
  const [groupBy, setGroupBy] = useState("");
  const [reviewColumn, setReviewColumn] = useState("needs_review");
  const [filters, setFilters] = useState<Row[]>([]);
  const type = types.find((t) => t.id === typeId);
  const save = async () => {
    const config: Row = { filters };
    if (kind === "board") config.group_by = groupBy;
    if (kind === "review") config.review_column = reviewColumn;
    const result = await perform(
      () =>
        post(`${base}/views`, { name, object_type_id: typeId, kind, config }),
      "Operator view created",
    );
    if (result) onSaved(result.id);
  };
  return (
    <Dialog title="Create an operator view" onClose={onClose}>
      <div className="dialog-content">
        <Form onSubmit={() => void save()}>
          <div className="form-grid">
            <Field label="View name">
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
                placeholder="Invoice review"
              />
            </Field>
            <Field label="Object type">
              <select
                value={typeId}
                onChange={(e) => {
                  setTypeId(e.target.value);
                  setGroupBy("");
                  setFilters([]);
                }}
                required
              >
                <option value="">Choose object type</option>
                {types.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="View layout">
              <select value={kind} onChange={(e) => setKind(e.target.value)}>
                <option value="table">Operational table</option>
                <option value="board">Board by property</option>
                <option value="review">Human review queue</option>
              </select>
            </Field>
            {kind === "board" && (
              <Field label="Group board by">
                <select
                  value={groupBy}
                  onChange={(e) => setGroupBy(e.target.value)}
                  required
                >
                  <option value="">Choose property</option>
                  {type?.properties.map((p) => (
                    <option key={p.name}>{p.name}</option>
                  ))}
                </select>
              </Field>
            )}
            {kind === "review" && (
              <Field
                label="Review flag column"
                hint="The queue includes rows whose review flag is true."
              >
                <input
                  list="review-properties"
                  value={reviewColumn}
                  onChange={(e) => setReviewColumn(e.target.value)}
                  required
                />
                <datalist id="review-properties">
                  {type?.properties.map((p) => (
                    <option key={p.name}>{p.name}</option>
                  ))}
                </datalist>
              </Field>
            )}
          </div>
          <h3 className="spaced-heading">Filters</h3>
          <p className="field-hint">
            All filter rules must match. Leave empty to show every object.
          </p>
          {filters.map((f, i) => (
            <div className="filter-row" key={i}>
              <select
                data-kiln-action="edit-filter-property"
                aria-label={`Filter ${i + 1} property`}
                value={f.column}
                onChange={(e) =>
                  setFilters((v) =>
                    v.map((r, j) =>
                      i === j ? { ...r, column: e.target.value } : r,
                    ),
                  )
                }
                required
              >
                <option value="">Property</option>
                {type?.properties.map((p) => (
                  <option key={p.name}>{p.name}</option>
                ))}
              </select>
              <select
                data-kiln-action="edit-filter-operation"
                aria-label={`Filter ${i + 1} operation`}
                value={f.operator}
                onChange={(e) =>
                  setFilters((v) =>
                    v.map((r, j) =>
                      i === j ? { ...r, operator: e.target.value } : r,
                    ),
                  )
                }
              >
                {[
                  "eq",
                  "ne",
                  "gt",
                  "gte",
                  "lt",
                  "lte",
                  "contains",
                  "is_null",
                ].map((op) => (
                  <option key={op}>{op}</option>
                ))}
              </select>
              <input
                data-kiln-action="edit-filter-value"
                aria-label={`Filter ${i + 1} value`}
                disabled={f.operator === "is_null"}
                value={valueText(f.value)}
                onChange={(e) =>
                  setFilters((v) =>
                    v.map((r, j) =>
                      i === j ? { ...r, value: parseValue(e.target.value) } : r,
                    ),
                  )
                }
              />
              <button
                data-kiln-action="remove-filter"
                className="icon-button"
                aria-label={`Remove filter ${i + 1}`}
                type="button"
                onClick={() => setFilters((v) => v.filter((_, j) => j !== i))}
              >
                <X size={15} />
              </button>
            </div>
          ))}
          <Button
            aria-label="Add filter"
            data-kiln-action="add-filter"
            onClick={() =>
              setFilters((v) => [
                ...v,
                { column: "", operator: "eq", value: "" },
              ])
            }
          >
            <Plus size={14} /> Add filter
          </Button>
          <div className="form-footer">
            <Button aria-label="Cancel" data-kiln-action="cancel" onClick={onClose}>Cancel</Button>
            <Button aria-label="Create view" data-kiln-action="create-view" type="submit" disabled={busy || !typeId}>
              Create view
            </Button>
          </div>
        </Form>
      </div>
    </Dialog>
  );
}
const providerDefaults: Record<string, { url: string; model: string }> = {
  local: { url: "http://127.0.0.1:1234/v1", model: "local-model" },
  openai: { url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  anthropic: { url: "https://api.anthropic.com/v1", model: "claude-haiku-4-5" },
  gemini: { url: "https://generativelanguage.googleapis.com/v1beta", model: "gemini-2.5-flash" },
  deepseek: { url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  openrouter: { url: "https://openrouter.ai/api/v1", model: "deepseek/deepseek-chat-v3-0324" },
};

export function Settings() {
  const { workspace, busy, perform } = useApp();
  const settingsPath = `/workspaces/${workspace.id}/settings/ai`;
  const settings = useResource<Row>(settingsPath);
  const [draft, setDraft] = useState<Row>({
    provider: "local",
    base_url: "http://127.0.0.1:1234/v1",
    model: "",
  });
  const [key, setKey] = useState("");
  const [token, setToken] = useState("");
  const [origin, setOrigin] = useState(getApiOrigin());
  const [edited, setEdited] = useState(false);
  useEffect(() => {
    if (settings.data && !edited) setDraft(settings.data);
  }, [settings.data, edited]);
  const change = (k: string, v: unknown) => {
    setDraft((d) => ({ ...d, [k]: v }));
    setEdited(true);
  };
  const save = async () => {
    const result = await perform(
      () =>
        put(settingsPath, {
          provider: draft.provider,
          base_url: draft.base_url,
          model: draft.model,
          ...(key ? { api_key: key } : {}),
        }),
      "Provider settings saved",
    );
    if (result) {
      setKey("");
      setEdited(false);
    }
  };
  return (
    <>
      <Heading title="Provider settings" />
      <div className="settings-content">
        <ResourceState
          loading={settings.loading}
          error={settings.error}
          retry={settings.reload}
        />
        <Section title="AI runtime" actions={<Settings2 size={18} />}>
          <Form onSubmit={() => void save()}>
            <div className="form-grid">
              <Field label="Provider">
                <select
                  value={draft.provider}
                  onChange={(e) => {
                    const p = e.target.value;
                    setKey("");
                    setDraft((d) => ({
                      ...d,
                      provider: p,
                      base_url: providerDefaults[p].url,
                      model: providerDefaults[p].model,
                      api_key_configured: false,
                    }));
                    setEdited(true);
                  }}
                >
                  <option value="local">
                    Local OpenAI-compatible (LM Studio / Ollama)
                  </option>
                  <option value="openai">OpenAI</option>
                  <option value="anthropic">Anthropic</option>
                  <option value="gemini">Google Gemini</option>
                  <option value="deepseek">DeepSeek</option>
                  <option value="openrouter">OpenRouter</option>
                </select>
              </Field>
              <Field
                label="Model identifier"
                hint="Enter the exact model ID served by this provider."
              >
                <input
                  value={draft.model ?? ""}
                  onChange={(e) => change("model", e.target.value)}
                  placeholder={
                    draft.provider === "local"
                      ? "Your loaded local model"
                      : "Provider model ID"
                  }
                  required
                />
              </Field>
              <Field
                label="Base URL"
                wide
                hint="For a local provider, the engine must be able to reach this address."
              >
                <input
                  type="url"
                  value={draft.base_url ?? ""}
                  onChange={(e) => change("base_url", e.target.value)}
                  required
                />
              </Field>
              <Field
                label={
                  draft.api_key_configured
                    ? "Replace API key (optional)"
                    : "API key (optional for local models)"
                }
                wide
                hint={
                  draft.api_key_configured
                    ? "A key is configured. The engine never returns its value. Leave blank to keep it."
                    : "Stored on the engine host. This field clears after saving."
                }
              >
                <input
                  type="password"
                  autoComplete="off"
                  spellCheck={false}
                  value={key}
                  onChange={(e) => setKey(e.target.value)}
                />
              </Field>
            </div>
            <div className="form-footer">
              <span className="key-state">
                {draft.api_key_configured ? (
                  <>
                    <Check size={14} /> Key configured
                  </>
                ) : (
                  "No saved API key"
                )}
              </span>
              <Button aria-label="Save provider settings" data-kiln-action="save-provider-settings" type="submit" disabled={busy}>
                <Save size={15} /> Save provider settings
              </Button>
            </div>
          </Form>
          <p className="settings-note">
            AI operations call this provider and validate its response against
            your output schema. A saved setting does not imply the provider is
            reachable. Provider failures are shown in the operation and run
            receipt.
          </p>
        </Section>
        <Section title="Web session authentication">
          <Form
            onSubmit={async () => {
              const result = await perform(() => {
                setSessionConnection(origin, token);
                return api("/health");
              }, "Session connection applied");
              if (result) setToken("");
            }}
          >
            <Field
              label="Engine origin (optional)"
              hint="Leave blank for the same-origin server. Applies only to this session."
            >
              <input
                type="url"
                value={origin}
                onChange={(e) => setOrigin(e.target.value)}
                placeholder="https://api.example.com"
              />
            </Field>
            <Field
              label="Engine session token"
              hint="Used only in memory for this browser session. It is never written to browser storage."
            >
              <input
                type="password"
                value={token}
                autoComplete="off"
                onChange={(e) => setToken(e.target.value)}
              />
            </Field>
            <Button aria-label="Apply session token" data-kiln-action="apply-session-token" type="submit" disabled={busy}>
              Apply session token <ExternalLink size={14} />
            </Button>
          </Form>
        </Section>
      </div>
    </>
  );
}
