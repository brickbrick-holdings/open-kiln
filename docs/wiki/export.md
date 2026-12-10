# Workflow export

Open a saved workflow and choose **Export** in Workflow Studio. Python produces a standalone runner. YAML and JSON describe the workflow and its schema metadata.

```text
GET /api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/export?format=python
```

With uv, the script's inline dependency list installs the packages used by that workflow. From an environment with those packages already installed, use `python` in place of `uv run`.

```shell
uv run workflow.py shipments.csv --output-dir out
uv run workflow.py invoices.parquet --dataset PURCHASE_ORDER_DATASET_ID=orders.csv --output-dir out
```

Use the dataset IDs from the exported specification for joins or ontology targets. Each run writes a manifest identifying the outputs. Draft external writes become local review files. Human approval and workspace relationship checks require the live engine.

For AI steps set `OPEN_KILN_AI_PROVIDER`, `OPEN_KILN_AI_MODEL` and the corresponding local provider key. For a custom endpoint, supply `OPEN_KILN_AI_BASE_URL` and `OPEN_KILN_CUSTOM_AI_KEY`. Downloads contain workflow definitions and schema metadata. They exclude stored workspace credentials and source rows.
