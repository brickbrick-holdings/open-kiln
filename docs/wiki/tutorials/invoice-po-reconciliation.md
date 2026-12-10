# Reconcile purchase orders and vendor invoices

An accounts-payable operator needs to answer two different questions. Does the invoice agree with a real purchase order? Does anything in the vendor's note still warrant investigation? This project shows why an invoice can pass an amount check and still need human review.

## Load four orders and five invoices

Start the engine, activate its Python environment and run the example from the repository root. It creates a fresh workspace, runs the deterministic matching workflow and installs a separate AI triage workflow. Copy the printed ID into `KILN_WORKSPACE` for the code below.

```shell
python examples/load.py invoice-po-reconciliation
```

Open **Data** to compare **Vendor invoices** (`invoice_id`) and **Purchase orders** (`po_id`). The example expresses all amounts as integer cents. The source invoice rows have empty classification, confidence and review fields. In **Ontology**, **Purchase order** links to **Reconciled invoice** by `po_id`, so the reviewer can open the source PO when one exists.

## Inspect the deterministic match

**Match invoices to purchase orders** left-joins on `po_id`. A left join preserves the invoice without a corresponding order. A formula first checks the order's existence, then its vendor code, then its total. The write step replaces **Reconciliation worksheet**, keyed on `invoice_id`. Open **Apps → Purchase order matches** to see the five results.

| Invoice | Result | Evidence |
| --- | --- | --- |
| INV-101 | matched | Both totals are 12500 cents and both vendors are SEDGE. |
| INV-102 | amount_mismatch | Invoice is 41500 cents against 37500 authorized. The note mentions rush freight. |
| INV-103 | missing_po | PO-999 does not appear in the order file. |
| INV-104 | matched | Both totals are 50000 cents. The note mentions a possible duplicate payment. |
| INV-105 | vendor_mismatch | Invoice lists LARCH while PO-104 lists BAY. |

The worksheet is an inspectable artifact even before a model is configured. To check it through the SDK:

```python
import os
from open_kiln_sdk import OpenKiln

api = OpenKiln(os.getenv("KILN_URL", "http://127.0.0.1:8000"), os.getenv("OPEN_KILN_TOKEN"))
w = os.environ["KILN_WORKSPACE"]
sheet = next(d for d in api.datasets(w) if d["name"] == "Reconciliation worksheet")
rows = api.dataset(w, sheet["id"])["rows"]
assert len(rows) == 5
for row in rows:
    print(row["invoice_id"], row["match_status"], row["vendor_note"])
```

## Classify exceptions and examine the proposed write

Configure a reachable structured-output provider in the workspace's AI settings. Open **Flag invoice exceptions for human review**. Inspect its three steps, then run the saved workflow.

1. **Classify** uses the vendor note and the full matched row. Its permitted labels are `clear`, `amount_dispute`, `no_purchase_order`, `possible_duplicate` and `vendor_change`. The confidence threshold is 0.8. Five uncached rows can make five model requests.
2. **Flag** sets `needs_review` when a deterministic mismatch exists, the classification differs from `clear`, or the classifier marked low confidence. Even a confidently clear AI result cannot override a missing order. A possible duplicate on a numerical match can still enter the queue.
3. **Request approval** stages the proposed results as a draft for the five reconciled invoices. In **Runs**, inspect per-row inputs, validated classifications, confidences and usage. Actual model labels and the number of extra flagged matches can vary.

```json
{"column":"needs_review","expression":"match_status != 'matched' or classification != 'clear' or needs_review"}
```

## Approve and resolve

In **Apps**, open the pending **Request approval for the triage results** draft. Compare it with the run evidence. Approving it persists updated records into the worksheet's ontology projection. Rejecting it leaves the projection as it was. Open the saved **Invoice exceptions** view to see only rows with `needs_review=true`. The three objective discrepancies enter the queue after an approved successful run. Inspect how the chosen model treated INV-104.

For an investigated case, open that row, select **Resolve invoice exception**, submit `{"needs_review":false}` and approve the resulting action draft. The case leaves the filtered queue. Its source rows and audit receipt remain available. Re-running the matching workflow replaces the worksheet and resets its triage fields. Start the loader again to obtain a separate practice workspace. [Review and action semantics](/docs/ontology.md)
