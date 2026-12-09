# Open Kiln v1 API contract

Shared implementation boundary. Base `/api/v1`. JSON except file uploads. Identifiers are opaque strings. Backend errors use `{"detail":"..."}`. Default development address `http://127.0.0.1:8000`. Web Vite proxies `/api` to it. Optional `OPEN_KILN_TOKEN` requires `Authorization: Bearer ...`; desktop obtains URL/token from Tauri `connection` command. With a configured engine token, health is public and the webhook ingestion route uses its own source secret. All other data routes and MCP require the engine bearer token.

## Storage and workspaces

- `GET /health` -> `{status:"ok",version:"0.1.0"}`.
- `GET /workspaces` -> `Workspace[]` (`{id,name,created_at}`).
- `POST /workspaces` `{name}` -> Workspace.
- `POST /workspaces/{w}/seed` -> `{datasets:Dataset[],object_types:ObjectType[],workflows:Workflow[]}`; imports committed fictional sample, idempotent per workspace.

## Ingestion

- `GET /workspaces/{w}/datasets` -> `Dataset[]`.
- `POST /workspaces/{w}/ingest/file` multipart `file`, optional `name` -> Dataset.
- `POST /workspaces/{w}/ingest/rows` `{name,rows:Record[],primary_key?:string,mode?:"replace"|"append"|"upsert",dataset_id?:string}` -> Dataset.
- `POST /workspaces/{w}/sources` SourceSpec -> Source with `{id,name,kind,config,last_sync_at?,last_error?,dataset_id?}`.
- `GET /workspaces/{w}/sources` -> Source[].
- `POST /workspaces/{w}/sources/{s}/sync` -> HTTP 202 with job_id. Poll GET /workspaces/{w}/jobs/{job_id}. Use ?sync=true for a blocking Dataset response.
- `POST /workspaces/{w}/sources/{s}/webhook` JSON rows/body; header `X-Webhook-Secret`.
- `GET /workspaces/{w}/datasets/{d}?limit=100&offset=0` -> `{dataset:Dataset,rows:Record[],total:number}`.
- `GET /workspaces/{w}/datasets/{d}/revisions` -> dataset revision metadata[].

Dataset = `{id,workspace_id,name,row_count,schema:Column[],primary_key:string|null,revision_id,created_at,updated_at,schema_diff?:object}`. Column = `{name,type,nullable,primary_key?:boolean}`. Include `_lineage` as hidden/inspectable metadata in row records (list of provenance references); operators may preview it but cannot overwrite it.

SourceSpec = `{name,kind:"rest"|"sqlite"|"postgres"|"webhook"|"sheets",config:Record}`. REST config `{url,records_path?,headers?,mode?,primary_key?}`; use env secret references, redact saved secrets in GET. SQLite config `{path,table}` only on trusted local engine; cloud mode forbids arbitrary host paths. PostgreSQL `{dsn_env,table}`. Webhook `{secret_env}`; upload SQLite as a dataset file also supported. Sheets `{url}` accepts published CSV/export. Engine handles SSRF boundaries and incremental state. UI must expose relevant fields with explanations/errors.

## Ontology

- `GET /workspaces/{w}/ontology` -> `{object_types:ObjectType[],link_types:LinkType[],actions:ActionType[]}`.
- `POST /workspaces/{w}/ontology/types` ObjectTypeSpec -> ObjectType.
- `PUT /workspaces/{w}/ontology/types/{id}` ObjectTypeSpec -> ObjectType (versioned).
- `POST /workspaces/{w}/ontology/links` LinkTypeSpec -> LinkType.
- `POST /workspaces/{w}/ontology/actions` ActionTypeSpec -> ActionType.
- `GET /workspaces/{w}/objects/{type_id}?q=&limit=100` -> `{rows:Record[],total:number}`.
- `GET /workspaces/{w}/objects/{type_id}/{record_id}/links` -> `{link_type:LinkType,object_type:ObjectType,rows:Record[]}[]`.
- `POST /workspaces/{w}/actions/{action_id}/execute` `{record_id,parameters:Record}` -> `{id,status,result}` (audit receipt).

ObjectTypeSpec = `{name,dataset_id,primary_key,properties:Property[]}`. ObjectType adds `{id,workspace_id,version,created_at}`. Property = `{name,source_column,type:"string"|"integer"|"number"|"boolean"|"date",required?:boolean}`.
LinkTypeSpec = `{name,source_type_id,target_type_id,source_property,target_property,cardinality:"1:1"|"1:N"|"M:N",match:"exact"|"fuzzy",threshold?:number}`; LinkType adds id.
ActionTypeSpec = `{name,object_type_id,kind:"update"|"webhook"|"workflow",config:Record}`; update config `{allowed_properties:string[]}`, webhook `{url}`, workflow `{workflow_id}`; ActionType adds id.

## Workflows and run history

- `GET /workspaces/{w}/workflows` -> Workflow[].
- `POST /workspaces/{w}/workflows` WorkflowSpec -> Workflow.
- `PUT /workspaces/{w}/workflows/{id}` WorkflowSpec -> Workflow.
- `POST /workspaces/{w}/workflows/compile` `{prompt,dataset_id}` -> WorkflowSpec. Real selected LLM; fail visibly if unavailable. Compiles inspectable IR, never auto-runs.
- `POST /workspaces/{w}/workflows/{id}/run` `{}` -> HTTP 202 with run_id. Poll GET /workspaces/{w}/runs/{run_id}. Use ?sync=true for the blocking compatibility response.
- `POST /workspaces/{w}/workflows/preview` WorkflowSpec -> `{steps:StepSnapshot[],rows:Record[]}`; no external side effects in preview, show errors requiring real execution.
- `GET /workspaces/{w}/runs` -> Run summaries[].
- `GET /workspaces/{w}/runs/{id}` -> Run.
- `POST /workspaces/{w}/runs/{id}/replay` `{fresh?:boolean}` -> HTTP 202 with run_id. The default replay uses exact pinned revisions/config and recorded AI/HTTP outputs, suppresses repeated mutations.
- `GET /workspaces/{w}/audit` -> audited actions[].

WorkflowSpec = `{name,dataset_id,nodes:Node[]}`. Workflow adds `{id,workspace_id,version,created_at,updated_at}`.
Node = `{id,type,label,inputs:string[],config:Record}`. No inputs means source dataset. Types/config:

| type | config |
|---|---|
| filter | `{column,operator:"eq"|"ne"|"gt"|"gte"|"lt"|"lte"|"contains"|"is_null",value}` |
| join | `{dataset_id,left_on,right_on,how:"left"|"inner"}` |
| aggregate | `{group_by:string[],aggregations:{column,op:"sum"|"count"|"avg"|"min"|"max",as:string}[]}` |
| formula | `{column,expression}` restricted arithmetic/comparison/boolean grammar; no eval/SQL injection |
| regex | `{source_column,pattern,output_column,group?:number}` |
| http | `{url,method:"GET"|"POST",output_column,body_columns?:string[]}` |
| write_ontology | `{object_type_id}` |
| ai_extract | `{source_column,prompt,output_schema:JSONSchema}` |
| ai_classify | `{source_column,prompt,labels:string[],threshold:number}` outputs classification/confidence/needs_review |
| ai_enrich | `{source_column,prompt,output_schema:JSONSchema,context_type_id?:string,context_property?:string}` |

A run has an ID, workspace, workflow version, input revision, step receipts and timestamps. Queue receipts use `queued`. The worker advances the run to `running`, then `succeeded`, `failed` or `cancelled`. Older successful receipts and successful blocking `?sync=true` responses use `completed`.

Each step records counts, duration, schema differences and immutable input/output revision IDs. Run detail shows up to five rows or traces per side. The step endpoint accepts `side=input|output|diff|ai_calls`, a nonnegative `offset` and `limit=1..1000`. It returns `{rows,total,offset,limit}`. A diff entry has `{change:"input_only"|"output_only",row}`. The comparison ignores engine lineage and preserves duplicate counts. Source rows and traces retain their original lineage.

## Operator apps and provider settings

- `GET /workspaces/{w}/views` -> View[].
- `POST /workspaces/{w}/views` `{name,object_type_id,kind:"table"|"board"|"review",config:Record}` -> View with id.
- `GET /workspaces/{w}/views/{id}/rows` -> `{rows:Record[],total:number}`. config `{group_by?,review_column?,filters?}`.
- `GET /settings/ai` -> `{provider,base_url,model,api_key_configured:boolean}` (no key value).
- `PUT /settings/ai` `{provider:"local"|"openai"|"anthropic"|"gemini",base_url,model,api_key?:string}` -> redacted settings. Never persist/display keys in workspace exports.

## Verification and ownership

Contract changes require notifying parallel implementers. Keep keys/names consistent. All endpoints resolve workspace ownership, validate schemas and return bounded errors. Production runtime must never contain fixture outputs masquerading as external connector or LLM execution. Tests may use temporary databases and local test HTTP endpoints; label those as contract tests, separate from live-provider validation.

## Workbench operations

The workbench supports DELETE on a workspace or on a named dataset, source, object type, link, action, view or workflow within it. A dependent live definition or active job returns HTTP 409. Deleting a dataset removes its current definition. Its immutable revisions remain available for historical runs until the workspace is removed.

Cancel a run with `POST /workspaces/{w}/runs/{run_id}/cancel`. A queued task can be removed immediately. A running task checks cancellation between steps and before each new model or HTTP call. Effects that already completed retain their audit history. Poll the run until it reaches a terminal status. The local engine runs two jobs concurrently and admits 16 queued or running jobs in total. On restart it marks interrupted jobs as failed so an operator can inspect and retry them.

Actions and external writes default to draft_review. Operators list proposals with GET /workspaces/{w}/reviews and decide them with POST /workspaces/{w}/reviews/{id}/approve or /reject. Workflow ROI settings accept minutes_per_record and labor_hourly_usd. GET /workspaces/{w}/roi-summary?month=YYYY-MM computes the period receipt, with format=markdown or format=csv for export.

GET /workspaces/{w}/template exports definitions. POST /workspaces/from-template accepts {name,template} and returns a new empty workspace with remapped definitions. Reconfigure the stripped provider, connector and client-specific values before use.

GET and PUT /workspaces/{w}/settings/ai manage the scoped provider. The existing /settings/ai config supplies local-instance defaults. The server omits API keys from responses.

## Embedding and MCP

Use create_app(store=..., auth_middleware=..., ai_hook=..., extra_routers=[...]) to install a StoreProtocol backend, an ASGI middleware class, provider metering and additional routers. Without injection, the factory opens the local store when called. The stdio bridge and Streamable HTTP endpoint use the same workspace services and review policies. Connect using /mcp?workspace=<id> or launch python -m open_kiln.mcp_server --workspace <id> while the engine is running. The MCP Connect control generates client-specific configuration.
