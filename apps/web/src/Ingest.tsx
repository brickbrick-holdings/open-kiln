import { useEffect, useRef, useState } from "react";
import { Cable, Database, Plus, RefreshCw, Upload, X } from "lucide-react";
import { api, date, post, short } from "./api";
import type { Dataset, Row } from "./api";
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
  useApp,
  useResource,
} from "./ui";

export function Ingest() {
  const { workspace, busy, perform } = useApp();
  const base = "/workspaces/" + workspace.id;
  const datasets = useResource<Dataset[]>(base + "/datasets");
  const sources = useResource<Row[]>(base + "/sources");
  const [datasetId, setDatasetId] = useState(
    () => new URLSearchParams(location.search).get("dataset") || "",
  );
  const [sourceId, setSourceId] = useState("");
  const [offset, setOffset] = useState(0);
  const [tab, setTab] = useState("Rows");
  const [dialog, setDialog] = useState<"add" | "upload" | "connect" | null>(
    null,
  );
  const [dragging, setDragging] = useState(false);
  const [job, setJob] = useState<{
    id: string;
    source: string;
    status: string;
  } | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (datasets.data && !datasets.data.some((d) => d.id === datasetId)) {
      setDatasetId(datasets.data[0]?.id || "");
      setOffset(0);
    }
  }, [datasets.data, datasetId]);
  const activeDataset = sourceId ? "" : datasetId;
  const dataset = datasets.data?.find((d) => d.id === activeDataset);
  const source = sources.data?.find((s) => s.id === sourceId);
  const preview = useResource<{ rows: Row[]; total: number }>(
    activeDataset
      ? base + "/datasets/" + activeDataset + "?limit=100&offset=" + offset
      : null,
  );
  const revisions = useResource<Row[]>(
    activeDataset && tab === "Revisions"
      ? base + "/datasets/" + activeDataset + "/revisions"
      : null,
  );
  function selectDataset(id: string) {
    setDatasetId(id);
    setSourceId("");
    setOffset(0);
    setTab("Rows");
  }
  const upload = async (file: File) => {
    const form = new FormData();
    form.append("file", file);
    const result = await perform(
      () => api<Dataset>(base + "/ingest/file", { method: "POST", body: form }),
      "Imported " + file.name,
    );
    if (result) {
      selectDataset(result.id);
      setDialog(null);
    }
    if (fileInput.current) fileInput.current.value = "";
  };
  const sync = async (s: Row) => {
    const res = await perform(() => post(base + "/sources/" + s.id + "/sync"));
    if (res?.job_id)
      setJob({ id: res.job_id, source: s.id, status: res.status });
  };
  useEffect(() => {
    if (!job || !["running", "queued"].includes(job.status)) return;
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      try {
        const res = await api<Row>(base + "/jobs/" + job.id);
        if (cancelled) return;
        setJob({ ...job, status: res.status });
        if (res.status === "succeeded") {
          sources.reload();
          datasets.reload();
          preview.reload();
        } else if (res.status === "failed") {
          await perform(async () => {
            throw Error(res.error || "Source sync failed");
          });
        }
      } catch (e) {
        if (!cancelled) {
          setJob({ ...job, status: "unknown" });
          await perform(async () => {
            throw e;
          });
        }
      }
    }, 700);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [base, job]);
  const syncSource =
    source ?? sources.data?.find((s) => s.dataset_id === activeDataset);
  const syncing = job && ["running", "queued"].includes(job.status);
  const chooseSource = (id: string) => {
    setSourceId(id);
    setOffset(0);
  };
  return (
    <>
      <Heading title="Data">
        <Button onClick={() => setDialog("upload")}>
          <Upload size={14} />
          Upload
        </Button>
        <Button onClick={() => setDialog("connect")}>
          <Cable size={14} />
          Connect
        </Button>
        {syncSource && syncSource.kind !== "webhook" && (
          <Button
            disabled={busy || !!syncing}
            onClick={() => void sync(syncSource)}
          >
            <RefreshCw size={14} />
            {syncing && job && job.source === syncSource.id
              ? job.status
              : "Sync"}
          </Button>
        )}
        {(source || dataset) && (
          <DeleteButton
            path={
              base +
              (source ? "/sources/" + source.id : "/datasets/" + dataset!.id)
            }
            name={(source ?? dataset)!.name}
            onDeleted={() => {
              if (source) setSourceId("");
              else setDatasetId("");
            }}
          />
        )}
      </Heading>
      <div className="module-layout data-workbench">
        <aside className="data-rail">
          <div className="rail-toolbar">
            <h2>Library</h2>
            <button
              className="icon-button"
              aria-label="Add data or source"
              onClick={() => setDialog("add")}
            >
              <Plus size={15} />
            </button>
          </div>
          <Collection
            title="Datasets"
            items={(datasets.data ?? []).map((d) => ({
              id: d.id,
              name: d.name,
              detail:
                d.row_count.toLocaleString() +
                " rows · " +
                short(d.revision_id),
            }))}
            selected={activeDataset}
            onSelect={selectDataset}
            empty="No datasets"
          >
            <ResourceState
              loading={datasets.loading}
              error={datasets.error}
              retry={datasets.reload}
            />
          </Collection>
          <Collection
            title="Sources"
            items={(sources.data ?? []).map((s) => ({
              id: s.id,
              name: s.name,
              detail:
                s.kind +
                " · " +
                (job && job.source === s.id
                  ? job.status
                  : s.last_error
                    ? "Failed"
                    : s.last_sync_at
                      ? date(s.last_sync_at)
                      : "Awaiting data"),
            }))}
            selected={sourceId}
            onSelect={chooseSource}
            empty="No sources"
          >
            <ResourceState
              loading={sources.loading}
              error={sources.error}
              retry={sources.reload}
            />
          </Collection>
        </aside>
        <div className="module-content">
          {source ? (
            <>
              <div className="dataset-title">
                <Cable size={17} />
                <h2>{source.name}</h2>
                <code>{source.kind}</code>
              </div>
              <div className="metadata-strip">
                <span>
                  Last sync <time>{date(source.last_sync_at)}</time>
                </span>
                {source.dataset_id && (
                  <Button onClick={() => selectDataset(source.dataset_id)}>
                    Open dataset
                  </Button>
                )}
              </div>
              {source.last_error && (
                <p className="error-banner">{source.last_error}</p>
              )}
              {source.kind === "webhook" && (
                <Section title="Delivery endpoint">
                  <code>
                    /api/v1{base}/sources/{source.id}/webhook
                  </code>
                  <p className="field-hint">
                    Send JSON records with the X-Webhook-Secret header.
                  </p>
                </Section>
              )}
              <Section title="Source configuration">
                <dl className="record-fields">
                  {Object.entries(source.config ?? {}).map(([key, value]) => (
                    <div key={key}>
                      <dt>{key}</dt>
                      <dd>
                        {typeof value === "object"
                          ? JSON.stringify(value)
                          : String(value)}
                      </dd>
                    </div>
                  ))}
                </dl>
              </Section>
            </>
          ) : dataset ? (
            <>
              <div className="dataset-title">
                <Database size={17} />
                <h2>{dataset.name}</h2>
                <span className="mono">
                  {dataset.row_count.toLocaleString()} rows ·{" "}
                  {dataset.schema.length} columns
                </span>
              </div>
              <div className="metadata-strip">
                <span>
                  Revision{" "}
                  <code title={dataset.revision_id}>
                    {short(dataset.revision_id)}
                  </code>
                </span>
                <span>
                  Primary key <code>{dataset.primary_key || "None"}</code>
                </span>
                <span>
                  Updated <time>{date(dataset.updated_at)}</time>
                </span>
              </div>
              <Tabs
                items={["Rows", "Schema", "Revisions"]}
                value={tab}
                onChange={setTab}
              />
              {tab === "Rows" && (
                <>
                  <ResourceState
                    loading={preview.loading}
                    error={preview.error}
                    retry={preview.reload}
                  />
                  {preview.data && (
                    <>
                      <DataTable
                        rows={preview.data.rows}
                        offset={offset}
                        columnTypes={Object.fromEntries(
                          dataset.schema.map((c) => [c.name, c.type]),
                        )}
                      />
                      <div className="table-footer">
                        <span>
                          {preview.data.total
                            ? String(offset + 1) +
                              "–" +
                              Math.min(offset + 100, preview.data.total) +
                              " of " +
                              preview.data.total.toLocaleString() +
                              " rows"
                            : "0 rows"}
                        </span>
                        <div className="actions">
                          <Button
                            disabled={offset === 0 || preview.loading}
                            onClick={() =>
                              setOffset((v) => Math.max(0, v - 100))
                            }
                          >
                            Previous
                          </Button>
                          <Button
                            disabled={
                              offset + 100 >= preview.data.total ||
                              preview.loading
                            }
                            onClick={() => setOffset((v) => v + 100)}
                          >
                            Next
                          </Button>
                        </div>
                      </div>
                    </>
                  )}
                </>
              )}
              {tab === "Schema" && (
                <>
                  <div className="table-region">
                    <table>
                      <thead>
                        <tr>
                          <th>Column</th>
                          <th>Type</th>
                          <th>Nullable</th>
                          <th>Key</th>
                        </tr>
                      </thead>
                      <tbody>
                        {dataset.schema.map((c) => (
                          <tr key={c.name}>
                            <td>{c.name}</td>
                            <td>{c.type}</td>
                            <td>{c.nullable ? "Yes" : "No"}</td>
                            <td>
                              {c.name === dataset.primary_key
                                ? "Primary key"
                                : "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="padded">
                    <Json
                      value={dataset.schema_diff ?? {}}
                      label="Schema change from previous revision"
                    />
                  </div>
                </>
              )}
              {tab === "Revisions" && (
                <>
                  <ResourceState
                    loading={revisions.loading}
                    error={revisions.error}
                    retry={revisions.reload}
                  />
                  {revisions.data && <DataTable rows={revisions.data} />}
                </>
              )}
            </>
          ) : (
            <Empty
              title="No dataset selected"
              action={
                <Button onClick={() => setDialog("upload")}>
                  <Upload size={14} /> Upload a file
                </Button>
              }
            />
          )}
        </div>
      </div>
      {dialog && (
        <Dialog
          title={
            dialog === "connect"
              ? "Connect source"
              : dialog === "upload"
                ? "Upload data"
                : "Add to library"
          }
          onClose={() => setDialog(null)}
        >
          {dialog === "add" ? (
            <div className="dialog-content actions">
              <Button onClick={() => setDialog("upload")}>
                <Upload size={15} /> Upload file
              </Button>
              <Button onClick={() => setDialog("connect")}>
                <Cable size={15} /> Connect source
              </Button>
            </div>
          ) : dialog === "connect" ? (
            <SourceForm
              base={base}
              onClose={() => setDialog(null)}
              onSaved={(id) => {
                chooseSource(id);
                setDialog(null);
              }}
            />
          ) : (
            <section
              className={"import-zone " + (dragging ? "dragging" : "")}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                if (!busy && e.dataTransfer.files[0])
                  void upload(e.dataTransfer.files[0]);
              }}
            >
              <Upload size={22} />
              <h2>Drop a file here</h2>
              <p>CSV, JSON, JSONL, XLSX, Parquet, SQLite, PDF or EML</p>
              <input
                ref={fileInput}
                type="file"
                aria-label="Choose data file"
                disabled={busy}
                accept=".csv,.json,.jsonl,.ndjson,.xlsx,.parquet,.sqlite,.sqlite3,.db,.pdf,.eml"
                onChange={(e) => {
                  if (e.target.files?.[0]) void upload(e.target.files[0]);
                }}
              />
            </section>
          )}
        </Dialog>
      )}
    </>
  );
}
function SourceForm({
  base,
  onClose,
  onSaved,
}: {
  base: string;
  onClose: () => void;
  onSaved: (id: string) => void;
}) {
  const { busy, perform } = useApp();
  const [name, setName] = useState("");
  const [kind, setKind] = useState("rest");
  const [config, setConfig] = useState<Row>({ url: "", mode: "replace" });
  const [headers, setHeaders] = useState<{ name: string; value: string }[]>([]);
  const set = (key: string, value: unknown) =>
    setConfig((c) => ({ ...c, [key]: value }));
  const save = async () => {
    const cleaned = Object.fromEntries(
      Object.entries(config).filter(([, v]) => v !== "" && v !== undefined),
    );
    if (kind === "rest" && headers.length)
      cleaned.headers = Object.fromEntries(
        headers.filter((h) => h.name).map((h) => [h.name, h.value]),
      );
    const result = await perform(
      () => post(`${base}/sources`, { name, kind, config: cleaned }),
      "Source connected. Sync it to ingest data.",
    );
    if (result) onSaved(result.id);
  };
  return (
    <Section
      title="Connect a source"
      className="editor-section"
      actions={
        <button
          className="icon-button"
          aria-label="Close source form"
          onClick={onClose}
        >
          <X size={18} />
        </button>
      }
    >
      <Form onSubmit={() => void save()}>
        <div className="form-grid">
          <Field label="Source name">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Client database"
              required
            />
          </Field>
          <Field label="Connection type">
            <select
              value={kind}
              onChange={(e) => {
                setKind(e.target.value);
                setConfig(
                  e.target.value === "rest" ? { url: "", mode: "replace" } : {},
                );
              }}
            >
              <option value="rest">REST API</option>
              <option value="sheets">Published Google Sheet</option>
              <option value="sqlite">SQLite database</option>
              <option value="postgres">PostgreSQL database</option>
              <option value="webhook">Incoming webhook</option>
            </select>
          </Field>
          {["rest", "sheets"].includes(kind) && (
            <Field
              label={
                kind === "sheets"
                  ? "Published CSV / export URL"
                  : "Endpoint URL"
              }
              wide
              hint="The engine checks remote destinations. Loopback and private-network targets depend on engine configuration."
            >
              <input
                type="url"
                value={config.url ?? ""}
                onChange={(e) => set("url", e.target.value)}
                required
                placeholder="https://…"
              />
            </Field>
          )}
          {kind === "rest" && (
            <>
              <Field
                label="Records path"
                hint="Dot-separated path to the rows in the response, such as data.items."
              >
                <input
                  value={config.records_path ?? ""}
                  onChange={(e) => set("records_path", e.target.value)}
                  placeholder="data.items"
                />
              </Field>
              <Field label="Sync mode">
                <select
                  value={config.mode ?? "replace"}
                  onChange={(e) => set("mode", e.target.value)}
                >
                  <option value="replace">Replace dataset</option>
                  <option value="append">Append new rows</option>
                  <option value="upsert">Update by primary key</option>
                </select>
              </Field>
              <Field
                label="Primary key column"
                hint="Required for upsert; use a stable source identifier."
              >
                <input
                  value={config.primary_key ?? ""}
                  onChange={(e) => set("primary_key", e.target.value)}
                />
              </Field>
              <div className="wide">
                <h3>Request headers</h3>
                <p className="field-hint">
                  For secrets, use an engine environment reference such as{" "}
                  <code>{"${CRM_TOKEN}"}</code>. Saved secrets are redacted.
                </p>
                {headers.map((h, i) => (
                  <div className="inline-fields" key={i}>
                    <input
                      aria-label={`Header ${i + 1} name`}
                      placeholder="Authorization"
                      value={h.name}
                      onChange={(e) =>
                        setHeaders((items) =>
                          items.map((v, j) =>
                            j === i ? { ...v, name: e.target.value } : v,
                          ),
                        )
                      }
                    />
                    <input
                      aria-label={`Header ${i + 1} value`}
                      placeholder="${CRM_TOKEN}"
                      autoComplete="off"
                      value={h.value}
                      onChange={(e) =>
                        setHeaders((items) =>
                          items.map((v, j) =>
                            j === i ? { ...v, value: e.target.value } : v,
                          ),
                        )
                      }
                    />
                    <Button
                      onClick={() =>
                        setHeaders((items) => items.filter((_, j) => j !== i))
                      }
                    >
                      Remove
                    </Button>
                  </div>
                ))}
                <Button
                  onClick={() =>
                    setHeaders((v) => [...v, { name: "", value: "" }])
                  }
                >
                  <Plus size={14} /> Add header
                </Button>
              </div>
            </>
          )}
          {kind === "sqlite" && (
            <>
              <Field
                label="Database file path"
                hint="On the trusted local engine machine. Cloud deployments reject arbitrary host paths."
              >
                <input
                  value={config.path ?? ""}
                  onChange={(e) => set("path", e.target.value)}
                  placeholder="C:/data/operations.sqlite"
                  required
                />
              </Field>
              <Field label="Table name">
                <input
                  value={config.table ?? ""}
                  onChange={(e) => set("table", e.target.value)}
                  required
                />
              </Field>
            </>
          )}
          {kind === "postgres" && (
            <>
              <Field
                label="Connection environment variable"
                hint="Set the connection string on the engine host. Enter its variable name here."
              >
                <input
                  value={config.dsn_env ?? ""}
                  onChange={(e) => set("dsn_env", e.target.value)}
                  placeholder="OPERATIONS_DATABASE_URL"
                  required
                />
              </Field>
              <Field label="Table name">
                <input
                  value={config.table ?? ""}
                  onChange={(e) => set("table", e.target.value)}
                  required
                />
              </Field>
            </>
          )}
          {kind === "webhook" && (
            <Field
              label="Secret environment variable"
              wide
              hint="Set this variable on the engine host. Send its value in the X-Webhook-Secret header."
            >
              <input
                value={config.secret_env ?? ""}
                onChange={(e) => set("secret_env", e.target.value)}
                placeholder="INTAKE_WEBHOOK_SECRET"
                required
              />
            </Field>
          )}
        </div>
        <div className="form-footer">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={busy}>
            Save source
          </Button>
        </div>
      </Form>
    </Section>
  );
}
