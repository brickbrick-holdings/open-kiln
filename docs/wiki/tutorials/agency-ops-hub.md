# Build an agency client and invoice hub

Start with three clients and five invoices. Give account operators a way to follow a client to its invoices, prioritize late balances and produce a monthly receipt showing what ran and how estimated time savings were calculated.

## Create the workspace and map the hub

From a checkout, launch the engine and use its Python environment to run the command below. In an existing empty workspace, **Load sample agency workspace** performs the equivalent seed operation. Use either entry point for this walkthrough.

```shell
python examples/load.py agency-ops-seed
```

Select **Agency operations**. In **Ontology**, examine the **Client** type backed by Clients (`id`, `name`, `contact_email`, `industry`) and **Invoice** backed by Invoices (`id`, `client_id`, `amount`, `days_overdue`, `status` and review fields). **Client invoices** is an exact 1:N relationship from Client.`id` to Invoice.`client_id`. Open Cedar Workshop (`client-001`) to find its 2400 and 850 invoices.

## Operate the overdue queue

Open **Apps → Overdue invoices** and inspect `invoice-001`, `invoice-003` and `invoice-005`. This saved table filters `days_overdue > 30`. In **Workflows**, **Overdue client totals** uses the same filter and then aggregates by `client_id`. Set the workflow's ROI assumptions before running it if you want its first receipt to include time and labor estimates.

The following script uses `KILN_WORKSPACE` from the loader, a local SDK installation and the connection environment from the [quickstart](/docs/quickstart.md). It writes a new workflow version with sample assumptions (six minutes per input record, USD 40 per labor hour) and runs it once.

```python
import os
from open_kiln_sdk import OpenKiln

api = OpenKiln(os.getenv("KILN_URL", "http://127.0.0.1:8000"), os.getenv("OPEN_KILN_TOKEN"))
w = os.environ["KILN_WORKSPACE"]
flow = next(f for f in api.workflows(w) if f["name"] == "Overdue client totals")
spec = {k: flow[k] for k in ("name", "dataset_id", "nodes", "triggers") if k in flow}
spec["roi"] = {"minutes_per_record": 6, "labor_hourly_usd": 40}
api.update_workflow(w, flow["id"], spec)
run = api.run_workflow(w, flow["id"])
assert run["status"] == "completed", run.get("error")
print({r["client_id"]: r["balance"] for r in run["steps"][-1]["output"]})
```

Expect `client-001: 2400`, `client-002: 3700` and `client-003: 650`. In Runs open the first step to distinguish the five inspected invoices from the three that passed the filter. The source rows and revisions explain every balance.

## Record a decision

For an invoice whose payment has actually been confirmed, choose **Mark invoice paid** and set `{"status":"paid"}`. Inspect the draft in Apps before approving. Check the resulting record and audit receipt. This action edits the status property. The example overdue table filters on days overdue, so a status change alone leaves its membership unchanged.

Optionally configure a provider, run **AI invoice triage**, and inspect its proposed write. Approving writes classifications into the invoice projection. **AI triage review** lists rows below the classifier's 0.8 confidence threshold. The model determines its own confidences, so an empty queue is possible. Use **Approve triage** with `{"needs_review":false}` for an investigated item, then approve the action draft.

## Export the monthly ROI receipt

In **Runs**, select the UTC month and export the monthly ROI receipt. The receipt counts completed eligible runs finished within the month. Ordinary replays that reused recorded effects are excluded. The calculation pins the workflow's ROI assumptions at execution time. With only the example run above, five records × six minutes gives 30 estimated minutes saved, or USD 20. These are estimates. The invoice balances are actual sums over the sample.

To save the current UTC month's report from a POSIX shell, use the workspace ID and bearer credential from the walkthrough.

```shell
W="${KILN_URL:-http://127.0.0.1:8000}/api/v1/workspaces/$KILN_WORKSPACE"
MONTH="$(date -u +%Y-%m)"
curl -fsS -H "Authorization: Bearer ${OPEN_KILN_TOKEN:-}" "$W/roi-summary?month=$MONTH&format=markdown" -o agency-receipt.md
curl -fsS -H "Authorization: Bearer ${OPEN_KILN_TOKEN:-}" "$W/roi-summary?month=$MONTH&format=csv" -o agency-receipt.csv
```

The JSON form exposes run and input counts, AI calls and cache hits, classifications below threshold, review decisions and estimated savings. Compare those figures with the month’s run history before sharing the receipt. [API reference](/docs/api.md)
