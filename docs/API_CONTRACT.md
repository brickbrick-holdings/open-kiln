# Open Kiln v1 API contract

Shared implementation boundary. Base `/api/v1`. JSON except file uploads. Identifiers are opaque strings. Backend errors use `{"detail":"..."}`. Default development address `http://127.0.0.1:8000`. Web Vite proxies `/api` to it. Optional `OPEN_KILN_TOKEN` requires `Authorization: Bearer ...`; desktop obtains URL/token from Tauri `connection` command. All endpoints below except health are authenticated when token configured.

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
- `POST /workspaces/{w}/sources/{s}/sync` -> Dataset. On-demand polling; no laptop schedule.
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
- `POST /workspaces/{w}/workflows/{id}/run` `{}` -> Run (completed/failed with step snapshots, no fake success).
- `POST /workspaces/{w}/workflows/preview` WorkflowSpec -> `{steps:StepSnapshot[],rows:Record[]}`; no external side effects in preview, show errors requiring real execution.
- `GET /workspaces/{w}/runs` -> Run summaries[].
- `GET /workspaces/{w}/runs/{id}` -> Run.
- `POST /workspaces/{w}/runs/{id}/replay` `{fresh?:boolean}` -> Run; default uses exact pinned revisions/config and recorded AI/HTTP outputs, suppresses repeated mutations.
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

Run = `{id,workspace_id,workflow_id,workflow_version,status:"running"|"completed"|"failed",started_at,finished_at,input_revision_id,steps:StepSnapshot[],error?:string,replayed_from?:string}`.
StepSnapshot = `{node_id,type,label,status,input_count,output_count,input:Record[],output:Record[],duration_ms,error?:string,traceback?:string,schema_diff?:object,ai_calls?:object[]}`. Snapshot output includes row provenance. AI traces record prompt, model, provider, usage, latency, validated result/cache flag, in protected local run data.

## Operator apps and provider settings

- `GET /workspaces/{w}/views` -> View[].
- `POST /workspaces/{w}/views` `{name,object_type_id,kind:"table"|"board"|"review",config:Record}` -> View with id.
- `GET /workspaces/{w}/views/{id}/rows` -> `{rows:Record[],total:number}`. config `{group_by?,review_column?,filters?}`.
- `GET /settings/ai` -> `{provider,base_url,model,api_key_configured:boolean}` (no key value).
- `PUT /settings/ai` `{provider:"local"|"openai"|"anthropic"|"gemini",base_url,model,api_key?:string}` -> redacted settings. Never persist/display keys in workspace exports.

## Verification and ownership

Contract changes require notifying parallel implementers. Keep keys/names consistent. All endpoints resolve workspace ownership, validate schemas and return bounded errors. Production runtime must never contain fixture outputs masquerading as external connector or LLM execution. Tests may use temporary databases and local test HTTP endpoints; label those as contract tests, separate from live-provider validation.
