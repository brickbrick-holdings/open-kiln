# Five-minute quickstart

Trace a balance from an invoice to a client and then to a workflow result. The walkthrough uses the fictional agency sample and runs entirely without an AI provider. Installation and image builds take additional time.

## Open the workbench

| Edition | Start here | Where the data lives |
| --- | --- | --- |
| Web | Sign in to the hosted workbench or open your organization's deployment. Pick an organization and create a workspace named **Agency walkthrough**. | The selected deployment and workspace. |
| Desktop | Launch the native Open Kiln app and create **Agency walkthrough**. The installer bundles the web UI and a loopback engine. Keep the app open during runs and MCP sessions. | The current OS user's app-data directory. |
| Docker | From the checkout, set a random `OPEN_KILN_TOKEN` in a private `.env`, then run the commands below. Open `http://127.0.0.1:8000` and enter the token under Connection. | The persistent `kiln-data` Docker volume. |

```shell
docker compose up --build -d
curl -fsS http://127.0.0.1:8000/api/v1/health
```

For a development checkout with the prerequisites installed, start `python scripts/dev.py` and open `http://127.0.0.1:5173`. Installation, backups, connector networking and model setup are in [Self-hosting](/docs/self-hosting.md).

## Load data and follow a relationship

1. Choose **Load sample agency workspace** in the new workspace. **Data** now contains three clients and five invoices. Open **Invoices** and find `invoice-001` with amount `2400` and `days_overdue` of `45`.
2. In **Ontology**, inspect the **Invoice** type. Its key maps to `id`. Follow the **Client invoices** relationship to **Cedar Workshop** (`client-001`). Cedar has two invoices, only one of which is more than 30 days overdue.
3. Open **Workflows** and select **Overdue client totals**. Its filter keeps invoices over 30 days overdue, and its aggregate sums `amount` by `client_id`. Preview, then run the saved workflow. In **Runs**, inspect the step inputs, three output groups and source references.
4. Open **Apps → Overdue invoices**. The table lists the three qualifying invoices. The grouped balances are 2400 for Cedar Workshop, 3700 for Northstar Bicycle Co and 650 for Juniper Studio.

## Repeat through the Python SDK

Install the repository SDK with `python -m pip install -e packages/sdk`. This example creates a separate workspace and runs the same deterministic workflow. For a protected engine, set `OPEN_KILN_TOKEN` in the calling environment. Use an identity that can create a workspace.

```python
import os
from open_kiln_sdk import OpenKiln

api = OpenKiln(os.getenv("KILN_URL", "http://127.0.0.1:8000"), os.getenv("OPEN_KILN_TOKEN"))
w = api.create_workspace("Agency API walkthrough")["id"]
seed = api.seed(w)
flow = next(f for f in seed["workflows"] if f["name"] == "Overdue client totals")
run = api.run_workflow(w, flow["id"])
assert run["status"] == "completed", run.get("error")
print([(row["client_id"], row["balance"]) for row in run["steps"][-1]["output"]])
```

## Start another project

Activate the repository's engine Python environment and run one command from the checkout root. Each command creates a new workspace and prints its ID. The guides below use that ID in `KILN_WORKSPACE`.

```shell
python examples/load.py agency-ops-seed
python examples/load.py supply-chain-bronze-silver
python examples/load.py invoice-po-reconciliation
```

Clean a 154-row supplier feed in [Bronze to Silver](/docs/bronze-to-silver.md), investigate a suspected duplicate payment in [Invoice reconciliation](/docs/tutorials/invoice-po-reconciliation.md), or add a monthly ROI receipt in [Agency operations](/docs/tutorials/agency-ops-hub.md).
