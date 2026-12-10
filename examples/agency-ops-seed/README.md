# Fictional agency operations

All organizations, contacts and invoices are fictional. Contact domains use `.example`.

From the repo root, run `python examples/load.py agency-ops-seed` against your running local engine. Select **Agency operations** in the workbench and run **Overdue client totals**. The input includes five invoices. Three are more than 30 days overdue, with balances of 2400, 3700 and 650 for the three clients.

Load through **Load sample agency workspace** or `POST /api/v1/workspaces/{id}/seed`. It is never loaded on startup. The endpoint creates typed Clients and Invoices, their relationship, an update action, an overdue table view, a deterministic totals workflow and an AI triage workflow. AI triage requires a configured, reachable provider and has no fabricated results.

The identical CSVs are bundled as package data in `open_kiln/sample` for desktop installs.

The invoice CSV starts with null `classification`, `confidence`, and `needs_review` values. Configure a reachable AI provider, then run **AI invoice triage**. Its classifier writes validated results into the Invoice ontology; confidence below 0.8 places an invoice in **AI triage review**. No model result is supplied by the sample.

To approve a reviewed invoice, execute its **Approve triage** action with `{"needs_review": false}`. This creates an audit receipt, persists the decision as a dataset revision, and removes the invoice from the review queue. The existing paid-status action and overdue totals workflow remain available.
