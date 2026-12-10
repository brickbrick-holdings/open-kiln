# Export a workflow and run it locally

A saved version can travel as declarative JSON or YAML, or as a runnable Python file. Use the supply-chain project to reproduce its 150 Silver suppliers and four quarantined rows from a CSV with the Open Kiln service offline.

## Download a saved version

In **Workflows**, open **Clean and publish suppliers** and choose **Export → Python script**. Save it as `workflow.py`. The same menu exports YAML and JSON. To download using a shell, set `KILN_WORKSPACE` and `KILN_WORKFLOW` to the IDs of the loaded workspace and saved workflow. The commands use POSIX shell and curl.

```shell
API="${KILN_URL:-http://127.0.0.1:8000}/api/v1/workspaces/$KILN_WORKSPACE"
curl -fsS -H "Authorization: Bearer ${OPEN_KILN_TOKEN:-}" "$API/workflows/$KILN_WORKFLOW/export?format=python" -o workflow.py
curl -fsS -H "Authorization: Bearer ${OPEN_KILN_TOKEN:-}" "$API/workflows/$KILN_WORKFLOW/export?format=json" -o workflow.json
```

Inspect `workflow.json` for `format`, `schema_version`, `workflow_version`, `workflow`, `datasets` and `object_types`. Dataset bindings identify names, schemas and primary keys. Saved prompts and HTTP URLs are part of the workflow definition, so review them before sharing. The export excludes source rows and runtime credentials.

## Execute the supplier workflow

From the repository root, with the script saved there, run the following. The generated script declares its dependencies inline for uv and requires Python 3.11 or later. A Python environment already containing the declared dependencies can run `python workflow.py` directly.

```shell
uv run workflow.py --help
uv run workflow.py examples/supply-chain-bronze-silver/suppliers.csv --output-dir supplier-output
```

The runner reads CSV or Parquet and uses DuckDB to produce local Parquet files. Start in a new output directory for a clean comparison. `manifest.json` maps target dataset names and terminal node IDs to actual filenames. Inspect the published tables using the engine environment or any Python environment with DuckDB installed.

```python
import json
from pathlib import Path
import duckdb

out = Path("supplier-output")
manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
for name, filename in manifest["datasets"].items():
    count = duckdb.sql("SELECT count(*) AS n FROM read_parquet(?)", params=[str(out / filename)]).fetchone()[0]
    print(name, count)
```

Expect **Suppliers - Silver** with 150 rows and **Suppliers - Quarantine** with four. Existing output files provide state for later append/upsert runs. Supply `--dataset ID=path.csv` for each additional input reported by `--help`, including join datasets or the existing state needed by a named target. For the invoice matching workflow the root input is `vendor_invoices.csv` and the binding for **Purchase orders** should reference `purchase_orders.csv`.

## Run provider and effectful nodes deliberately

All exports declare DuckDB, httpx and Pydantic. Regex and AI workflows declare their extra packages when needed. For AI nodes, set `OPEN_KILN_AI_PROVIDER`, `OPEN_KILN_AI_MODEL` and the provider's environment credential (such as `DEEPSEEK_API_KEY`) in the process running the script. A custom AI endpoint uses `OPEN_KILN_AI_BASE_URL` and, if required, `OPEN_KILN_CUSTOM_AI_KEY`. Model requests happen in that process, independently of the workspace budget and row cache.

HTTP nodes require `--allow-http-origin https://api.example.org` for each intended origin. Draft-review writes produce review JSON files in the output directory. Automatic ontology writes update mapped local dataset files. The hosted review queue, workspace relationship enforcement, and background triggers belong to a running engine. Use the [workflow reference](/docs/workflows.md) to compare node semantics before moving a job.
