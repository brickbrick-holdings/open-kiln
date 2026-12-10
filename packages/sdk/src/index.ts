export type Row = Record<string, unknown>;
export interface Workspace { id: string; name: string; created_at: string }
export interface Column { name: string; type: string; nullable: boolean; primary_key?: boolean }
export interface Dataset {
  id: string; workspace_id: string; name: string; row_count: number; schema: Column[];
  primary_key: string | null; revision_id: string; created_at: string; updated_at: string;
  schema_diff?: Row;
}
export interface WorkflowNode { id: string; type: string; label: string; inputs: string[]; config: Row }
export type WorkflowTrigger =
  | {type: 'on_ingest'; dataset_id: string}
  | {type: 'cron'; schedule: string; timezone?: string};
export interface WorkflowSpec { name: string; dataset_id: string; nodes: WorkflowNode[]; triggers?: WorkflowTrigger[] }
export interface LineageGraph { nodes: Row[]; edges: Row[]; feedback_edges: Row[] }
export interface Workflow extends WorkflowSpec { id: string; workspace_id: string; version: number; created_at: string; updated_at: string }
export interface StepSnapshot {
  node_id: string; type: string; label: string; status: string; input_count: number;
  output_count: number; input: Row[]; output: Row[]; duration_ms: number;
  error?: string; traceback?: string; schema_diff?: Row; ai_calls?: Row[];
}
export interface Run {
  id: string; workspace_id: string; workflow_id: string; workflow_version: number;
  status: 'queued' | 'running' | 'completed' | 'succeeded' | 'failed' | 'cancelled'; started_at: string | null; finished_at: string | null;
  input_revision_id: string; steps: StepSnapshot[]; error?: string; replayed_from?: string;
  trigger_source?: 'manual' | 'on_ingest' | 'cron' | 'mcp';
}
export interface RunSummary extends Omit<Run, 'steps'> { step_count: number }
export interface IngestRows { name: string; rows: Row[]; primary_key?: string; mode?: 'replace' | 'append' | 'upsert'; dataset_id?: string }
export interface ObjectTypeSpec {
  name: string; dataset_id: string; primary_key: string;
  properties: {name: string; source_column: string; type: 'string' | 'integer' | 'number' | 'boolean' | 'date'; required?: boolean}[];
}
export interface ObjectType extends ObjectTypeSpec { id: string; workspace_id: string; version: number; created_at: string }
export interface ActionSpec { name: string; object_type_id: string; kind: 'update' | 'webhook' | 'workflow'; execution_mode?: 'auto' | 'draft_review'; config: Row }
export interface Action extends ActionSpec { id: string }
export interface ActionReceipt { id: string; status: string; result: unknown }

export class OpenKilnError extends Error {
  constructor(public readonly status: number, public readonly detail: unknown) {
    super(typeof detail === 'string' ? detail : `Open Kiln returned HTTP ${status}`);
    this.name = 'OpenKilnError';
  }
}

/** Uses the same authenticated API as the operator UI. Tokens stay in memory. */
export class OpenKiln {
  private readonly baseUrl: string;
  private readonly token?: string;
  private readonly fetcher: typeof fetch;
  constructor(options: {baseUrl?: string; token?: string; fetch?: typeof fetch} = {}) {
    this.baseUrl = (options.baseUrl ?? 'http://127.0.0.1:8000').replace(/\/+$/, '');
    this.token = options.token;
    this.fetcher = options.fetch ?? globalThis.fetch.bind(globalThis);
  }

  async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const headers = new Headers({Accept: 'application/json'});
    if (this.token) headers.set('Authorization', `Bearer ${this.token}`);
    const multipart = body instanceof FormData;
    if (body !== undefined && !multipart) headers.set('Content-Type', 'application/json');
    const response = await this.fetcher(`${this.baseUrl}/api/v1${path}`, {
      method, headers, body: body === undefined ? undefined : multipart ? body : JSON.stringify(body),
    });
    const payload: unknown = await response.json().catch(() => ({detail: 'Response was not JSON'}));
    if (!response.ok) {
      const detail = payload && typeof payload === 'object' && 'detail' in payload ? payload.detail : payload;
      throw new OpenKilnError(response.status, detail);
    }
    return payload as T;
  }

  health() { return this.request<{status: string; version: string}>('GET', '/health'); }
  workspaces() { return this.request<Workspace[]>('GET', '/workspaces'); }
  createWorkspace(name: string) { return this.request<Workspace>('POST', '/workspaces', {name}); }
  seed(workspace: string) { return this.request<{datasets: Dataset[]; object_types: ObjectType[]; workflows: Workflow[]}>('POST', `/workspaces/${id(workspace)}/seed`, {}); }
  datasets(workspace: string) { return this.request<Dataset[]>('GET', `/workspaces/${id(workspace)}/datasets`); }
  lineage(workspace: string) { return this.request<LineageGraph>('GET', `/workspaces/${id(workspace)}/lineage`); }
  previewWorkflow(workspace: string, spec: WorkflowSpec) {
    return this.request<{rows: Row[]; steps: StepSnapshot[]; impact: Row}>('POST', `/workspaces/${id(workspace)}/workflows/preview`, spec);
  }
  ingestRows(workspace: string, input: IngestRows) { return this.request<Dataset>('POST', `/workspaces/${id(workspace)}/ingest/rows`, input); }
  ingestFile(workspace: string, file: Blob, filename: string, name?: string) {
    const form = new FormData(); form.append('file', file, filename); if (name) form.append('name', name);
    return this.request<Dataset>('POST', `/workspaces/${id(workspace)}/ingest/file`, form);
  }
  dataset(workspace: string, dataset: string, limit = 100, offset = 0) {
    return this.request<{dataset: Dataset; rows: Row[]; total: number}>('GET', `/workspaces/${id(workspace)}/datasets/${id(dataset)}?limit=${limit}&offset=${offset}`);
  }
  workflows(workspace: string) { return this.request<Workflow[]>('GET', `/workspaces/${id(workspace)}/workflows`); }
  createWorkflow(workspace: string, input: WorkflowSpec) { return this.request<Workflow>('POST', `/workspaces/${id(workspace)}/workflows`, input); }
  updateWorkflow(workspace: string, workflow: string, input: WorkflowSpec) { return this.request<Workflow>('PUT', `/workspaces/${id(workspace)}/workflows/${id(workflow)}`, input); }
  runWorkflow(workspace: string, workflow: string) { return this.request<Run>('POST', `/workspaces/${id(workspace)}/workflows/${id(workflow)}/run?sync=true`, {}); }
  queueWorkflow(workspace: string, workflow: string) { return this.request<Run & {run_id:string}>('POST', `/workspaces/${id(workspace)}/workflows/${id(workflow)}/run`, {}); }
  cancelRun(workspace: string, run: string) { return this.request<{run_id:string;status:Run['status']}>('POST', `/workspaces/${id(workspace)}/runs/${id(run)}/cancel`, {}); }
  stepPage(workspace: string, run: string, node: string, side: 'input' | 'output' | 'ai_calls' | 'diff', offset = 0, limit = 100) {
    return this.request<{rows:Row[];total:number;offset:number;limit:number}>('GET', `/workspaces/${id(workspace)}/runs/${id(run)}/steps/${id(node)}?side=${side}&offset=${offset}&limit=${limit}`);
  }
  runs(workspace: string) { return this.request<RunSummary[]>('GET', `/workspaces/${id(workspace)}/runs`); }
  run(workspace: string, run: string) { return this.request<Run>('GET', `/workspaces/${id(workspace)}/runs/${id(run)}`); }
  replay(workspace: string, run: string, fresh = false) { return this.request<Run>('POST', `/workspaces/${id(workspace)}/runs/${id(run)}/replay?sync=true`, {fresh}); }
  createObjectType(workspace: string, input: ObjectTypeSpec) { return this.request<ObjectType>('POST', `/workspaces/${id(workspace)}/ontology/types`, input); }
  objects(workspace: string, type: string, query = '') { return this.request<{rows: Row[]; total: number}>('GET', `/workspaces/${id(workspace)}/objects/${id(type)}?q=${encodeURIComponent(query)}`); }
  createAction(workspace: string, input: ActionSpec) { return this.request<Action>('POST', `/workspaces/${id(workspace)}/ontology/actions`, input); }
  executeAction(workspace: string, action: string, recordId: string, parameters: Row = {}) {
    return this.request<ActionReceipt>('POST', `/workspaces/${id(workspace)}/actions/${id(action)}/execute`, {record_id: recordId, parameters});
  }
}
function id(value: string): string { return encodeURIComponent(value); }
