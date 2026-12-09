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

The Windows NSIS installer was built, installed and launched on Windows. The installed application passed authenticated readiness, rejected an unauthenticated workspace request with HTTP401, initialized its database in the OS application-data directory, handled a second instance and removed its engine processes/listener after a graceful close. A second lifecycle run passed with only Windows directories in `PATH`, without Python or Node. Native WebView inspection then loaded a fresh fictional workspace, displayed five invoices with nine fields and confirmed that the AI review queue initially contained zero objects. The test application was closed afterward.

Local installer: `apps/desktop/src-tauri/target/release/bundle/nsis/Open Kiln_0.1.0_x64-setup.exe`, 42,057,674 bytes, SHA256 `2f3da1ef13ab93c9a6c75f78b97a443a6339b8532cb143e4d80790b70ea473a9`. Ignored `build/desktop/verification.json`, `installed-verification.json` and `lifecycle.json` contain the source, binary, asset and lifecycle receipts. The build rejects changed source/assets rather than certifying an outdated package.

The actual [application and container run](https://github.com/brickbrick-holdings/open-kiln/actions/runs/48235823659) passed for implementation commit `e3b796d54e395dc9778880e20ecb47def96a54a5`, including a Docker build and authenticated container boot. This Windows host has no Docker executable; that container proof comes from the Linux CI runner.

The actual [native matrix run and downloadable artifacts](https://github.com/brickbrick-holdings/open-kiln/actions/runs/48235819186) passed on Windows (NSIS x64), macOS (app/DMG arm64) and Ubuntu22.04 (DEB/AppImage x64) for the same implementation commit. Those artifacts are unsigned. macOS/Linux GUI installation and operator flows have not been tested on physical machines; successful runner builds do not establish those behaviors.

## Deliberate limits and remaining live checks

- The default local model endpoint was unavailable. Real inference quality, hosted provider credentials and live PostgreSQL connectivity were not exercised.
- Runs/connectors are synchronous and on demand; there is no production scheduler. No recurring laptop worker, cloud model billing or provider account was activated.
- One engine process owns one data directory. A shared engine token grants access to that engine; workspaces do not provide separate-user/tenant authentication.
- Uploads are bounded to 25 MiB and datasets/step outputs to 100,000 rows. Fuzzy cardinality validation is bounded to one million candidate pairs.
- PDF ingestion extracts existing text, without OCR. Email ingestion requires a plain-text message body. Uploaded SQLite databases must contain one user table; the trusted local connector selects a specific table.
- Schema inference is value-based. Empty untyped inputs do not establish column types. Credential headers should use environment references; do not infer arbitrary custom-header sensitivity from their names.
- Source/AI traces and snapshots can contain confidential data. Keep storage and backups private. Multi-user authorization, signing/notarization, audit-retention policy and production rate limiting require deployment-specific work.

See ARCHITECTURE.md and the supplied PRODUCT_REQUIREMENTS.md for scope and trust boundaries.
