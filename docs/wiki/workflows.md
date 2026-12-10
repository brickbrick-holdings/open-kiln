# Workflow Studio and node reference

A workflow names its root `dataset_id` and a directed acyclic graph of nodes. Each node has a unique `id`, `type`, `label`, `inputs` containing predecessor IDs, and a validated `config`. Empty inputs read the root dataset. Multiple predecessors concatenate their outputs. Use a Join node to match records by key.

## Build and preview a workflow

Pick a dataset in **Workflows**, add steps in the canvas or linear view and set the configuration in the inspector. Save to create a version. Runs pin the workflow version and the revisions of the root and join datasets. To build the agency workflow in an empty editor, enter these two nodes.

```json
[
  {"id":"late","type":"filter","label":"More than 30 days overdue","inputs":[],
   "config":{"column":"days_overdue","operator":"gt","value":30}},
  {"id":"balance","type":"aggregate","label":"Balance by client","inputs":["late"],
   "config":{"group_by":["client_id"],"aggregations":[{"column":"amount","op":"sum","as":"balance"}]}}
]
```

Preview executes deterministic transformations against current inputs. For dataset and ontology writers, the impact summary includes additions, modifications, removals, unchanged rows, quarantined inputs, failed rows and column changes. Known targets carry their base revision, which may change before execution. Keyed targets compare rows by identity. A keyless replacement compares row multisets, so changed values count as a removal and an addition. Effects requiring draft approval are projections. If an external call is needed to know an output, inspect the reported partial or unavailable status.

Totals count each planned write operation. A second planned write to the same target can refer to the first via `base_node_id`. For the loaded supply-chain project, preview the saved version through the Python SDK:

```python
import os
from open_kiln_sdk import OpenKiln

api = OpenKiln(os.getenv("KILN_URL", "http://127.0.0.1:8000"), os.getenv("OPEN_KILN_TOKEN"))
w = os.environ["KILN_WORKSPACE"]
flow = next(f for f in api.workflows(w) if f["name"] == "Clean and publish suppliers")
spec = {k: flow[k] for k in ("name", "dataset_id", "nodes", "roi", "triggers") if k in flow}
impact = api.preview_workflow(w, spec)["impact"]
print(impact["status"], impact["unchanged"], impact["quarantined"])  # exact 150 4
```

## Deterministic nodes

| Node | Configuration | Output and behavior |
| --- | --- | --- |
| `filter` | `column`, `operator`, `value` | Keeps matching rows. Operators are `eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `contains`, `is_null`. The last ignores the value. |
| `join` | `dataset_id`, `left_on`, `right_on`, `how` | Inner or left equijoin. A left join retains unmatched rows with null right-side fields. Colliding right names use a `_right` suffix, then a numbered suffix if needed. |
| `aggregate` | `group_by` array and `aggregations` array | Use `{"column":"amount","op":"sum","as":"total"}`. Also supports `count`, `avg`, `min`, `max`. Empty grouping aggregates across the input. Count all rows with column `*`. |
| `formula` | `column`, `expression` | Writes a calculated column using field names, arithmetic, comparisons, booleans or a conditional expression, e.g. `amount * 1.05`. Expressions use the restricted evaluator. |
| `regex` | `source_column`, `pattern`, `output_column`, optional `group` | Returns the first match or selected capture group, with null for no match. Default group 0 returns the whole match. |
| `deduplicate` | `key_columns`, `keep`, optional `latest_by_column`, `quarantine_dataset_name` | Keep `first`, `last` or `latest_by_column`. Null or invalid keys and duplicate losers can be written to a separate replacement quarantine dataset. |
| `write_dataset` | `dataset_name`, `mode`, optional `primary_key` | Creates or updates the named dataset and passes its input rows downstream. `replace` republishes all rows, `append` retains prior rows, and `upsert` merges by key. Inspect the dataset revision and run ID in lineage. |
| `write_ontology` | `object_type_id` | Casts to mapped properties and upserts by the object's primary key. Default `execution_mode:"draft_review"` places the proposed write in Apps. A draft write must end its branch. |
| `http` | `url`, `method`, `output_column`, optional `body_columns` | Makes a GET or POST per row. POST sends the selected columns as JSON. JSON or text responses populate the output column. Draft-review POST requests wait for a human decision. |

## AI nodes and Copilot

| Node | Configuration | Output |
| --- | --- | --- |
| `ai_extract` | `source_column`, `prompt`, `output_schema` | Extracts validated fields from the source. For example, extract `invoice_id` from an email body. |
| `ai_classify` | `source_column`, `prompt`, `labels`, `threshold` | Adds `classification`, `confidence` and `needs_review`. Confidence strictly below the threshold flags a record. |
| `ai_enrich` | Extraction settings, optional `context_type_id` and `context_property` | Supplies row and source plus up to 100 context objects. Set a property present on both sides to narrow context. Validated fields merge into the row. |

The extraction schema must describe a JSON object. Define scalar types, required fields and `additionalProperties:false` when extra output would break downstream consumers. All three nodes validate model output locally. To keep a failed row inspectable, review the run's input and AI-call snapshot.

Copilot compiles a request into an editable workflow spec. Name real columns, choose the output identity and specify how to handle uncertainty. For example, “From Suppliers - Bronze, deduplicate supplier_id by latest updated_at, retain rejected rows in Suppliers - Quarantine, then replace Suppliers - Silver keyed on supplier_id.” Inspect all references and draft policies before saving. Paid model calls may be needed to compile.

## Triggers and run provenance

**Run** starts a manual execution. Use an optional `triggers` list on the saved workflow to admit events and schedules. Replace the sample ID with the root or a joined input dataset ID.

```json
{"triggers":[
  {"type":"on_ingest","dataset_id":"INPUT_DATASET_ID"},
  {"type":"cron","schedule":"0 9 * * MON-FRI","timezone":"America/Chicago"}
]}
```

An upload, connector sync or incoming webhook that commits a new revision of the watched dataset can enqueue an ingest run pinned to that revision. Cron supports a five-field expression (minute, hour, day of month, month, day of week) and the presets `hourly`, `daily` and `weekly`. Presets run on the hour, at midnight and on Sunday at midnight respectively. Use an IANA timezone. UTC is the default. The engine service must be running. The list can contain one cron entry and one ingest entry per watched input. Clear the list to disable triggers. Saved run receipts identify `trigger_source` as `manual`, `on_ingest`, `cron` or `mcp`.

## Inspect, cache and replay

Ingest receipts include the triggering dataset and revision in `trigger_context`. Cron receipts include the scheduled UTC instant. The scheduler skips nonexistent local times during a daylight-saving transition and can run at both instances of a repeated local time. Restarting resumes pending admissions. Cron intervals missed while the service was stopped have no historical backfill.

Runs shows queued and running work, the terminal status, per-step input/output counts and paginated snapshots. Select an AI step to inspect its input lineage, provider, model, raw or structured response as recorded, usage, latency and cache state. Cache identity includes the workspace, provider, model, endpoint, prompt with row context, and output schema. Changing one can cause a new provider call. Keep sensitive model traces inside the workspace.

Ordinary replay reuses pinned input revisions and recorded external-step outputs, suppressing repeated writes and AI/HTTP calls. A fresh replay (`{"fresh":true}`) runs effects again and bypasses the row AI cache. Choose it only when a new call or write is intended. For local files and an independent runtime, see [Workflow export](/docs/export.md).
