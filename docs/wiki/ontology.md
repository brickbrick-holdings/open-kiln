# Model the business ontology

The ontology is the workspace's Layer 1 Business Brain. An object type projects one dataset into named, typed properties, a link type connects two projections, and an action defines an operation that a person or agent may request. A useful first model is a client, its invoices and a reviewed change to one invoice's payment status.

## Choose a stable identity

Start from **Data** with a current dataset whose business key is unique and non-null. Map duplicates in a [Silver workflow](/docs/bronze-to-silver.md) first. In **Ontology** choose a dataset, name the type, select a primary key and map properties. The primary key names a *mapped property*. Its source column can have a different name.

```json
{
  "name":"Invoice",
  "dataset_id":"INVOICE_DATASET_ID",
  "primary_key":"invoice_number",
  "properties":[
    {"name":"invoice_number","source_column":"id","type":"string","required":true},
    {"name":"client_id","source_column":"client_id","type":"string"},
    {"name":"amount","source_column":"amount","type":"number"},
    {"name":"status","source_column":"status","type":"string"},
    {"name":"needs_review","source_column":"needs_review","type":"boolean"}
  ]
}
```

Use this body with `POST /api/v1/workspaces/{w}/ontology/types`, replacing the dataset ID. Keys must remain unique after conversion. `integer` accepts integral values, `number` requires a finite numeric value, `boolean` accepts true/false values or their text representations, and `date` expects an ISO calendar date. A nullable source may map to an optional property. A required property with a null value rejects the projection. Updating a type creates a version and checks affected relationship constraints.

## Define links and test their direction

| Cardinality | Example | Check |
| --- | --- | --- |
| 1:1 | Supplier to its current compliance profile | Source and target link properties must be unique. |
| 1:N | Client to invoices | One client ID can match multiple invoice rows. |
| M:N | Records grouped by a shared category | Multiple objects on either side may match the same category. |

Create the link in **Ontology** or post the following to `/ontology/links` under the workspace. Replace both IDs with object type IDs. The direction determines which side must be unique for 1:N.

```json
{"name":"Client invoices","source_type_id":"CLIENT_TYPE_ID","target_type_id":"INVOICE_TYPE_ID",
 "source_property":"id","target_property":"client_id","cardinality":"1:N","match":"exact"}
```

Exact links compare typed values and skip nulls. Fuzzy links compare case-folded text with a similarity threshold in [0,1], default 0.85. Use `"match":"fuzzy","threshold":0.93` to try a strict name match. Inspect several objects in Explorer and check for ambiguous names. A fuzzy relationship that violates its declared 1:1 or 1:N cardinality is rejected. Use identifiers and exact matches when they exist.

## Define a reviewed action

An `update` action uses an explicit list of editable properties. An action can instead run a saved workflow via `config.workflow_id` or call a webhook via `config.url`. Configure the write policy in the definition. This body creates a payment-status action using `POST /ontology/actions`.

```json
{"name":"Set invoice status","object_type_id":"INVOICE_TYPE_ID","kind":"update",
 "execution_mode":"draft_review","config":{"allowed_properties":["status"]}}
```

Submit `{"record_id":"invoice-001","parameters":{"status":"paid"}}` to `POST /actions/{id}/execute`. The draft contains an ID and `pending` status. In **Apps**, compare the proposed changes with the record before approving or rejecting. Approval checks for changes since the draft, applies the mutation and writes an audit receipt. Repeated decisions return a conflict. An application can inspect `GET /reviews?status=all` and `GET /audit`.

## Publish an operator view

In **Lineage**, select a dataset or object type to highlight its upstream sources and downstream workflows, links, apps and MCP exposure. Row counts, revisions and the latest recorded run provide context for a change. For example, **Suppliers - Bronze → Clean and publish suppliers → Suppliers - Silver → Supplier → Supplier register** traces the sample register back to the original delivery. In the API, `edges` describes the acyclic dependency graph. `feedback_edges` retains dependencies such as a workflow writing back to its own input.

A `table` presents rows, a `board` groups records in the UI, and a `review` view selects records where the configured review property is true. Create a review view with `{"name":"Needs review","kind":"review","object_type_id":"INVOICE_TYPE_ID","config":{"review_column":"needs_review"}}` via `POST /views`. A saved review view lists flagged business objects. The pending drafts queue lists proposed changes awaiting approval. The [invoice tutorial](/docs/tutorials/invoice-po-reconciliation.md) shows how these work together.
