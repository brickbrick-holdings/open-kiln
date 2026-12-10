# REST API, webhooks and SDKs

Use the engine **origin** (default `http://127.0.0.1:8000`). REST resources live under `/api/v1`. IDs are opaque. Most requests and responses are JSON. File uploads are multipart, while documentation and export endpoints can return text. The running deployment publishes request schemas at `/openapi.json` with an interactive explorer at `/api-docs` where enabled.

## Authenticate and discover the workspace

On a protected OSS server send `Authorization: Bearer TOKEN`. Desktop obtains its connection from the running app. Managed Cloud accepts its supported user identity, scoped workspace App Keys, or MCP-specific keys on the routes they authorize. An engine token and a workspace App Key have different privileges.

The POSIX shell examples assume `KILN_WORKSPACE` is your workspace ID and `OPEN_KILN_TOKEN` contains your credential for a protected instance. Point `KILN_URL` at a different origin as needed.

```shell
BASE="${KILN_URL:-http://127.0.0.1:8000}/api/v1"
W="$BASE/workspaces/$KILN_WORKSPACE"
curl -fsS "$BASE/health"
curl -fsS -H "Authorization: Bearer ${OPEN_KILN_TOKEN:-}" "$W/context.md"
curl -fsS -H "Authorization: Bearer ${OPEN_KILN_TOKEN:-}" "$W/datasets"
```

`GET /llms.txt` indexes the public guides and `GET /llms-full.txt` returns their combined Markdown. `GET /docs/{slug}.md` supports nested tutorial paths. These operate independently of the private `context.md` snapshot. `GET /robots.txt` and `GET /sitemap.xml` describe public crawlable resources.

## Workspace and data endpoints

The first table uses paths relative to `/api/v1`. All subsequent workspace tables use paths relative to `/api/v1/workspaces/{w}`.

| Method and path | Request or response |
| --- | --- |
| `GET /health` | Service status and version. |
| `GET /workspaces`, `POST /workspaces` | List accessible workspaces or create one with `{"name":"Operations"}`. |
| `POST /workspaces/from-template` | `{name,template}` creates a fresh workspace with remapped definitions and empty data. |
| `DELETE /workspaces/{w}` | Removes that workspace's data and definitions. Success returns 204. |
| `GET /settings/ai`, `PUT /settings/ai` | Local instance defaults. PUT accepts provider, base URL, model and optional API key. Responses expose configuration state. |

| Workspace method and path | Request or response |
| --- | --- |
| `POST /seed`, `GET /template` | Load the fictional agency sample or export reusable definitions for a new workspace. |
| `GET /context.md`, `GET /lineage` | Workspace Markdown inventory, or dependency graph with nodes, edges and separately identified feedback edges. |
| `GET /datasets` | Dataset IDs, current revisions, schemas, primary keys and row counts. |
| `GET /datasets/{id}` | Data page `{dataset,rows,total}` with `limit` (1–10000) and nonnegative `offset`. |
| `GET /datasets/{id}/revisions` | Immutable revision metadata including schema and source changes. |
| `POST /ingest/rows` | `{name,rows,primary_key?,dataset_id?,mode?}` creates a dataset or writes a new revision. |
| `POST /ingest/file` | Multipart `file` plus optional `name`, `dataset_id`, `mode` and `primary_key`. One file per request, up to 25 MiB. |
| `GET /sources`, `POST /sources` | List source definitions and sync state, or create `{name,kind,config}`. Kinds are `rest`, `sheets`, `sqlite`, `postgres` and `webhook`. |
| `POST /sources/{id}/sync`, `GET /jobs/{id}` | Start a source sync (202) and poll its job ID, or use `?sync=true` on sync for a blocking dataset result. |
| `POST /sources/{id}/webhook` | Ingest JSON into the bound workspace using the source's `X-Webhook-Secret`. |

Upload modes are `replace` (default), `append`, and `upsert`. To combine independent deliveries with duplicate business IDs in Bronze, submit the first file in append mode without a primary key. Reuse its dataset ID on each following append. Failed file requests leave preceding successes available. The new revision has the union of columns across its rows. CSV, JSON, JSONL, XLSX, Parquet, one-table SQLite, text-bearing PDF, and EML are supported. Engine-managed `_lineage` is reserved.

## Webhook walkthrough

Set `KILN_DELIVERY_SECRET` to the same high-entropy value in the sender and engine environments (or Workspace Secrets for that Cloud workspace). Create a source using a credential permitted to manage sources. Copy the returned source ID into `KILN_SOURCE`. Then send a JSON object, array or `{"rows":[...]}` to that source.

```shell
curl -fsS -H "Authorization: Bearer ${OPEN_KILN_TOKEN:-}" -H "Content-Type: application/json" \
  -d '{"name":"Order events","kind":"webhook","config":{"secret_env":"KILN_DELIVERY_SECRET","mode":"upsert","primary_key":"order_id"}}' "$W/sources"
curl -fsS -H "X-Webhook-Secret: $KILN_DELIVERY_SECRET" -H "Content-Type: application/json" \
  -d '{"rows":[{"order_id":"ORD-17","status":"shipped"}]}' "$W/sources/$KILN_SOURCE/webhook"
```

The returned dataset includes its new revision. Sending the same key in upsert mode updates that order. An enabled input trigger can enqueue a workflow for each committed revision, including a repeated delivery. The OSS endpoint rate-limits each workspace/source to 60 attempts per minute.

## Ontology, operations and workflow endpoints

| Workspace method and path | Request or response |
| --- | --- |
| `GET /ontology` | `{object_types,link_types,actions}`. |
| `POST /ontology/types`, `PUT /ontology/types/{id}` | Create or revise `{name,dataset_id,primary_key,properties}`. |
| `POST /ontology/links`, `POST /ontology/actions` | Create a relationship or an executable typed action. [Schemas and worked examples](/docs/ontology.md) |
| `GET /objects/{type_id}`, `GET /objects/{type_id}/{record_id}` | Search with `q` and `limit` (1–10000) or read a single object. |
| `GET /objects/{type_id}/{record_id}/links` | Relationship definition, target type and matching records per link. |
| `POST /actions/{id}/execute` | `{record_id,parameters,draft_only?}` returns a draft or an execution receipt. |
| `GET /views`, `POST /views`, `GET /views/{id}/rows` | List or create `{name,object_type_id,kind,config}`, or get `{rows,total}`. Kinds are table, board and review. |
| `GET /reviews` | Defaults to pending. Supported `status` values also include approved, rejected, applying, failed and all. |
| `POST /reviews/{id}/approve`, `POST /reviews/{id}/reject` | Record and apply a human decision. Already-decided drafts return 409. |
| `GET /audit`, `GET /roi-summary` | Audit events or monthly UTC metrics. Receipt query options are `month=YYYY-MM` and `format=json`, `markdown` or `csv`. |
| `GET /settings/ai`, `PUT /settings/ai` | Read or save workspace provider, `base_url`, `model` and optional `api_key`. GET returns `api_key_configured`. |
| `GET /workflows`, `POST /workflows`, `PUT /workflows/{id}` | List, create or revise spec `{name,dataset_id,nodes,roi?,triggers?}`. |
| `POST /workflows/compile` | `{prompt,dataset_id}` asks the configured model to generate an inspectable spec. |
| `POST /workflows/preview` | Submit the workflow spec for `{steps,rows,impact}`. Check `impact.status` and each target for exact or unresolved changes. |
| `POST /workflows/{id}/run` | Returns 202 plus run ID. `?sync=true` waits, `?draft_only=true` forces review on external write nodes. |
| `GET /workflows/{id}/export` | `format=json`, `yaml` or `python`. [Export guide](/docs/export.md) |
| `GET /runs`, `GET /runs/{id}` | Summaries or full run metadata with bounded step previews. Inspect `trigger_source` for origin. |
| `GET /runs/{id}/steps/{node_id}` | `side=input`, `output`, `diff` or `ai_calls` with `offset` and `limit` (1–1000). |
| `POST /runs/{id}/cancel`, `POST /runs/{id}/replay` | Request cancellation, or replay with `{fresh:false}`. Replay also accepts `?sync=true`. |

The workspace accepts `DELETE` on `/datasets/{id}`, `/sources/{id}`, `/ontology/types/{id}`, `/ontology/links/{id}`, `/ontology/actions/{id}`, `/views/{id}` and `/workflows/{id}`. Active work or a dependent definition can return 409. The engine preserves the historical revisions required by prior runs when deleting a current dataset definition.

## Cloud App Keys

An owner/admin in a paid or internal workspace uses `GET /app-keys` to list keys, `POST /app-keys` with `{"name":"Reporting","scopes":["read"]}` to issue one, and `DELETE /app-keys/{key_id}` to revoke it. These are managed Cloud extensions under the workspace prefix. Store the creation response's one-time `key` value in your secret manager. The service hashes the key and lists only metadata. Supply `Authorization: Bearer ok_app_…` in subsequent requests.

| Scope | Examples of authorized operations |
| --- | --- |
| `read` | Workspace datasets, views, selected reports, and `context.md`. |
| `write` | Upload files/rows and create or update supported definitions. |
| `run` | Execute actions, run or replay workflows, and start source syncs on allowed routes. |
| `mcp` | Open the MCP transport, paired with `read` or `run` as appropriate for the tool. |

Keys bind to one workspace, organization, issuing administrator and plan. Administrative endpoints and human decisions require an authorized user. A permission failure can be a forbidden route even when the key has every scope. MCP-only `ok_mcp_` keys support the MCP gateway and workspace context.

## Python and TypeScript SDKs

Use `python -m pip install -e packages/sdk` from a checkout for the synchronous Python client. The TypeScript package is a repository workspace package. Run `pnpm --filter @open-kiln/sdk build` before importing its ESM build. Give both client constructors the origin without `/api/v1`.

```python
import os
from open_kiln_sdk import OpenKiln

api = OpenKiln(os.getenv("KILN_URL", "http://127.0.0.1:8000"), os.getenv("OPEN_KILN_TOKEN"))
workspace = os.environ["KILN_WORKSPACE"]
for dataset in api.datasets(workspace):
    print(dataset["name"], dataset["row_count"], dataset["revision_id"])
```

In a repository-root `.mjs` file, use the built package directly as shown. Inside an app that declares the workspace dependency, import `OpenKiln` from `@open-kiln/sdk`.

```javascript
import { OpenKiln } from "./packages/sdk/dist/index.js";
const api = new OpenKiln({ baseUrl: process.env.KILN_URL, token: process.env.OPEN_KILN_TOKEN });
const datasets = await api.datasets(process.env.KILN_WORKSPACE);
console.table(datasets.map(({ name, row_count }) => ({ name, row_count })));
```

| Capability | Python methods | TypeScript methods |
| --- | --- | --- |
| Connection and workspace | `health`, `workspaces`, `create_workspace`, `seed` | `health`, `workspaces`, `createWorkspace`, `seed` |
| Data | `datasets`, `dataset`, `ingest_rows`, `ingest_file`, `lineage` | `datasets`, `dataset`, `ingestRows`, `ingestFile`, `lineage` |
| Definitions and preview | `workflows`, `create_workflow`, `update_workflow`, `preview_workflow` | `workflows`, `createWorkflow`, `updateWorkflow`, `previewWorkflow` |
| Run lifecycle | `run_workflow`, `queue_workflow`, `runs`, `run`, `step_page`, `cancel_run`, `replay` | `runWorkflow`, `queueWorkflow`, `runs`, `run`, `stepPage`, `cancelRun`, `replay` |
| Ontology and actions | `create_object_type`, `objects`, `create_action`, `execute_action` | `createObjectType`, `objects`, `createAction`, `executeAction` |
| Other JSON resources | `request(method,path,body)` | `request(method,path,body)` |

Both SDKs prepend `/api/v1` and parse successful responses as JSON. Use a regular HTTP client for 204 responses, Markdown pages and file downloads. `OpenKilnError` exposes HTTP status and detail. Async runs progress from queued to running and then succeeded, failed or cancelled. Successful blocking runs use `completed`. Check the run status even when HTTP returned 200. Cloud may return a structured `detail` with `code` and `dimension` on 402, or 429 when a rate window is exhausted.
