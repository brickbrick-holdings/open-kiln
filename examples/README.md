# Load an example workspace

Start the engine using the repository quickstart. Use the Python environment where you installed Open Kiln. From the repository root, run one command per workspace you want to create.

```sh
python examples/load.py agency-ops-seed
python examples/load.py supply-chain-bronze-silver
python examples/load.py invoice-po-reconciliation
```

The loader connects to `http://127.0.0.1:8000` and creates a fresh workspace each time. Use `--base-url https://your-engine.example` for another engine. If authentication is enabled, set `OPEN_KILN_TOKEN` in the calling shell. Refresh the workbench and select the workspace printed by the loader.

| Project | First thing to inspect |
| --- | --- |
| [Agency operations](agency-ops-seed/README.md) | Run **Overdue client totals** to group overdue balances by client. |
| [Supply chain](supply-chain-bronze-silver/README.md) | Compare six Bronze supplier rows with three Silver suppliers and three quarantined rows. |
| [Invoice reconciliation](invoice-po-reconciliation/README.md) | Open **Purchase order matches** to see two exact matches, an amount mismatch, a vendor mismatch and a missing order. |

All records are fictional. Loading uses local transformations and leaves AI workflows ready for an explicit run. Each project has its own guide. The workflow JSON files under the supply chain and invoice examples use dataset and object type names in ID fields. The loader replaces those names with the IDs assigned by your engine before saving each workflow.
