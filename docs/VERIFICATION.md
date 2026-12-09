# Open Kiln v0.1 verification

Evidence recorded during the December 8, 2026 build. This distinguishes application behavior from unavailable external services; it is not a production security certification.

## Passed locally

| Check | Observed result |
| --- | --- |
| `pnpm test` | 46 Python tests passed; one upstream Starlette/httpx TestClient deprecation warning |
| `pnpm --filter @open-kiln/web test` | Six behavior regressions passed |
| `pnpm typecheck` and `pnpm build` | Web and TypeScript SDK passed; Vite reports one approximately 557 KB minified application chunk |
| `python scripts/smoke_sdk.py` in repository venv | Python and TypeScript clients passed real engine HTTP authentication, multipart/row imports, workflow, replay, objects and actions; clean exit |
| `pnpm audit` | Zero reported vulnerabilities in the installed JavaScript dependency graph |
| Whitespace/source publication checks | Clean diff check; no matching private local paths, contact addresses, private keys or token patterns in publication scope |

Tests exercise real temporary DuckDB and SQLite stores, actual CSV/JSON/JSONL/Excel/Parquet/PDF/EML parsing, incremental REST against a local HTTP server, read-only SQLite, webhook authentication, typed ontology/action updates, linked-record invariants, DAG execution, snapshots and replay. Regression cases include concurrent appends, cast primary keys, aliases attempting to mutate identity, join-column collisions, unmatched left joins, fuzzy cardinality, malformed node configuration, Host/Origin checks, DNS pinning, PostgreSQL DSN overrides, regex timeouts, invalid AI outputs, failed-call traces, cache validation and pinned fresh replay.

AI adapter tests use explicitly labeled local protocol servers for local/OpenAI/Anthropic/Gemini request and structured-response contracts. They do not assert that a real model produced those responses. The seeded classification-to-ontology-to-review-to-approval test uses the same explicit protocol fixture; production paths perform actual configured model calls and fail visibly when unavailable.

## Rendered verification

The real browser loaded the fictional workspace, displayed source rows and lineage, explored typed objects and an operational invoice view, previewed five invoices into three overdue rows, ran the workflow, inspected the two input-only rows in its diff, and replayed with the same input revision and an original-run reference. Aggregate balances were 2400, 3700 and 650.

A separate reviewer inspected all five routes at desktop size and 390×844, including narrow checklist/table scrolling and visible keyboard focus. Its material inspector finding was corrected in two batches. Final recapture confirmed visible Close bounds within the narrow viewport, contained document width, wrapping text and focus restoration after Close/Escape. The final verdict cleared that listed fix; it was not a blanket accessibility certification.

The design detector returned no findings. Keyboard/visual checks do not replace a full assistive-technology or user study.

## Desktop and deployment

The Windows native build packages a real PyInstaller executable and Tauri shell. Build-time receipts under ignored `build/desktop/` record source, engine binary and web asset hashes, frozen API smoke results and packaged lifecycle results when run. The build rejects changed source/assets rather than certifying an outdated package. Windows bundle/lifecycle results will be added after final packaging completes.

GitHub CI definitions exercise the application and Docker container and provide a native Windows/macOS/Linux build matrix. A committed workflow is not evidence it passed: use the actual run result. This Windows host has no Docker executable, so no local Docker boot is claimed. Native macOS/Linux installers require those hosts and are not established by a Windows build.

## Deliberate limits and remaining live checks

- The default local model endpoint was unavailable. Real inference quality, hosted provider credentials and live PostgreSQL connectivity were not exercised.
- Runs/connectors are synchronous and on demand; there is no production scheduler. No recurring laptop worker, cloud model billing or provider account was activated.
- One engine process owns one data directory. A shared engine token grants access to that engine; workspaces do not provide separate-user/tenant authentication.
- Uploads are bounded to 25 MiB and datasets/step outputs to 100,000 rows. Fuzzy cardinality validation is bounded to one million candidate pairs.
- PDF ingestion extracts existing text, without OCR. Email ingestion requires a plain-text message body. Uploaded SQLite databases must contain one user table; the trusted local connector selects a specific table.
- Schema inference is value-based. Empty untyped inputs do not establish column types. Credential headers should use environment references; do not infer arbitrary custom-header sensitivity from their names.
- Source/AI traces and snapshots can contain confidential data. Keep storage and backups private. Multi-user authorization, signing/notarization, audit-retention policy and production rate limiting require deployment-specific work.

See ARCHITECTURE.md and the supplied PRODUCT_REQUIREMENTS.md for scope and trust boundaries.
