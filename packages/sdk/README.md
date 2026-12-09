# Open Kiln SDK

Small TypeScript and Python clients for the [v1 API](../../docs/API_CONTRACT.md). Both clients accept an engine origin and optional bearer token. They use the same workspace, ingestion, ontology, workflow, run and action routes as the UI. They do not connect to model providers directly.

## TypeScript

Build the workspace package with `pnpm --filter @open-kiln/sdk build`. Add `"@open-kiln/sdk": "workspace:*"` to another monorepo package. The package has not been published to npm.

```typescript
import { OpenKiln, OpenKilnError } from '@open-kiln/sdk';

const kiln = new OpenKiln({
  baseUrl: 'http://127.0.0.1:8000',
  token: process.env.OPEN_KILN_TOKEN,
});
const workspace = await kiln.createWorkspace('Invoice operations');
const dataset = await kiln.ingestRows(workspace.id, {
  name: 'Invoices', primary_key: 'id',
  rows: [{ id: 'INV-1', balance: 125 }, { id: 'INV-2', balance: 0 }],
});
const workflow = await kiln.createWorkflow(workspace.id, {
  name: 'Unpaid invoices', dataset_id: dataset.id,
  nodes: [{
    id: 'unpaid', type: 'filter', label: 'Positive balance', inputs: [],
    config: { column: 'balance', operator: 'gt', value: 0 },
  }],
});
const run = await kiln.runWorkflow(workspace.id, workflow.id);
if (run.status === 'failed') throw new Error(run.error);
console.log(run.steps.at(-1)?.output);
```

`ingestFile(workspaceId, blob, filename)` uses multipart upload. `createObjectType`, `createAction` and `executeAction` expose ontology mutation with an audit receipt. `request<T>(method, path, body)` reaches additional v1 endpoints; paths start after `/api/v1`. HTTP failures throw `OpenKilnError` with `status` and `detail`. Network errors remain standard fetch errors. Requires a browser or Node 20+ with fetch, Blob and FormData.

## Python

```sh
python -m pip install -e packages/sdk
```

```python
import os
from open_kiln_sdk import OpenKiln, OpenKilnError

kiln = OpenKiln(token=os.getenv("OPEN_KILN_TOKEN"))
workspace = kiln.create_workspace("Invoice operations")
dataset = kiln.ingest_rows(workspace["id"], "Invoices", [
    {"id": "INV-1", "balance": 125}, {"id": "INV-2", "balance": 0},
], primary_key="id")
workflow = kiln.create_workflow(workspace["id"], {
    "name": "Unpaid invoices", "dataset_id": dataset["id"],
    "nodes": [{"id": "unpaid", "type": "filter", "label": "Positive balance",
               "inputs": [], "config": {"column": "balance", "operator": "gt", "value": 0}}],
})
run = kiln.run_workflow(workspace["id"], workflow["id"])
assert run["status"] == "completed", run.get("error")
print(run["steps"][-1]["output"])
```

The Python client uses the standard library, returns decoded dictionaries and raises `OpenKilnError` for HTTP failures. Set `timeout=` for long workflows. `ingest_file(workspace_id, path)` sends a real multipart upload. Transport errors remain `urllib` exceptions.

## Extension points

For interactive work, call `queueWorkflow` (TypeScript) or `queue_workflow` (Python). Poll `run(workspace, run_id)` until it reaches a terminal status. `stepPage` and `step_page` read bounded input, output, diff or trace pages. `cancelRun` and `cancel_run` request cancellation. The existing `runWorkflow`, `run_workflow` and `replay` helpers request synchronous receipts for small scripts.

An extension is a client process that imports data, creates inspectable workflow definitions, or executes configured actions through the API. There is no arbitrary code upload endpoint, in-process plugin loader or marketplace. Keep credentials in environment variables; use source `dsn_env` / webhook `secret_env` references. Do not put secrets in workflow nodes or row payloads.

To add an engine node, extend node validation and execution in `packages/engine/src/open_kiln`, define a bounded config schema, preserve row `_lineage`, and record complete step snapshots. Add the matching structured editor in `apps/web`, update the API contract, and test deterministic replay. External effects must be explicit: preview cannot send requests or mutate ontology records; historical replay must reuse recorded output and suppress repeated mutations. A new connector must apply the engine's URL/path policy, redact saved secrets and maintain sync state. See [CONTRIBUTING](../../CONTRIBUTING.md).

Tokens grant full access to one engine. Clients retain them in memory. Supply user-managed tokens at runtime, never browser build variables, URLs, committed examples or logs.

After installing the engine and building the TypeScript package, `python scripts/smoke_sdk.py` exercises both SDKs against a real temporary engine: authentication, multipart/row ingestion, deterministic runs, replay and ontology actions. It makes no external provider calls and removes its temporary storage on exit.
