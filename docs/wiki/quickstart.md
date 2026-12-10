# Quickstart

Create a workspace from the instrument bar. Choose **Load sample agency workspace** for fictional Clients and Invoices, or open **Data** to upload your first CSV or Excel workbook.

1. Inspect the dataset schema and revision in Data.
2. Map a unique key and properties to an object type in Ontology.
3. In Workflows, select an input dataset, add a step, preview it and run the saved version.
4. Open a table or a review queue in Apps. Inspect step snapshots, AI usage and the monthly ROI receipt in Runs.

The four-step checklist tracks your workspace's progress. The source repository includes three loadable projects under `examples/`. See [Bronze to Silver](/docs/bronze-to-silver.md) to clean and materialize a dataset.

## Load an example from a checkout

Start the engine, activate its Python environment, and run one of these commands from the repository root. Each creates a new workspace.

```shell
python examples/load.py agency-ops-seed
python examples/load.py supply-chain-bronze-silver
python examples/load.py invoice-po-reconciliation
```

The supply-chain example retains rejected supplier rows for inspection. The reconciliation example joins purchase orders with vendor invoices and includes an AI workflow that routes exceptions to review. Configure a provider before executing AI steps.
