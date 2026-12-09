# Contributing

Open Kiln accepts focused changes that preserve inspectable operations, real connector/model results, data lineage and deterministic replay. Start with [PRODUCT.md](PRODUCT.md), [the requirements](docs/PRODUCT_REQUIREMENTS.md), [architecture](ARCHITECTURE.md) and [the API contract](docs/API_CONTRACT.md).

## Development

Use Python 3.13, Node 24 and the repository's pnpm version. Create `.venv`, install with `python -m pip install -c requirements-engine.lock -e 'packages/engine[test]' -e packages/sdk`, then `pnpm install`. Update runtime constraints deliberately with dependency changes. Run `scripts/dev.ps1` on Windows or `python scripts/dev.py` on other platforms. This starts temporary processes with logs under `build/dev`; Ctrl+C stops them.

Run `python scripts/check.py`, `pnpm typecheck`, `pnpm build` and `pnpm --filter @open-kiln/sdk build` before proposing a change. Tests may use temporary databases and local HTTP servers, but runtime code must not substitute fixtures for a failed external call. State which real providers/connectors and operating systems you tested. A CI configuration is not evidence that its jobs have run.

## Repository map

| Path | Responsibility |
| --- | --- |
| `apps/web` | Shared React operator UI and structured editors |
| `apps/desktop` | Tauri Rust lifecycle, permissions, native bundle config |
| `packages/engine` | API, validation, storage, connectors, workflows and providers |
| `packages/sdk` | API clients and extension examples |
| `examples/agency-ops-seed` | Explicitly loaded fictional sample source data |
| `scripts` | Foreground development/build/check helpers |
| `docs/API_CONTRACT.md` | Shared request/response boundary |

Keep contract changes synchronized across the engine, UI and SDK. Resolve every identifier through workspace ownership. Encode identifiers in clients, validate inputs in the server, parameterize database values and restrict interpolated identifiers. Store immutable revisions before changing an active definition. Never accept a caller-supplied `_lineage` value as provenance.

## Workflows and connectors

Every node has a bounded configuration schema, declared dependencies, a visible label and inspectable step snapshots. Include meaningful tests for DAG validation, failure behavior, row lineage and replay. Preview cannot perform external requests or mutations. Historical replay must reuse recorded external outputs and suppress writes; fresh execution must remain explicit. Fail when a provider is unavailable rather than creating a plausible result.

Connector code must apply the existing SSRF/path policy and redact credentials. Save environment references rather than embedding secrets in source specs. Keep sync on demand; adding a scheduler, service or paid integration is a separate design decision. New file parsers need size/type limits and malformed-input tests. New action types need auditable receipts and explicit effect boundaries.

## Interface and accessibility

Open into the workspace. Use the supplied warm-paper/slate surfaces, hairline borders, restrained brick accent and monospace data. Preserve keyboard access, readable labels and visible error states. Avoid invented metrics, decorative marketing screens and unavailable controls. Non-technical operators must be able to see input, transform and output without reading code.

## Native builds

Run `python scripts/build_desktop.py --bundles <native format>` on the target OS with [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/). The PyInstaller engine must match that OS and architecture; cross-compiling the Rust wrapper alone does not create a cross-platform bundle. The helper verifies a real frozen engine and records hashes in `build/desktop/verification.json`. Do not commit generated engine binaries or private runtime data. Keep `Cargo.lock` and `pnpm-lock.yaml` reviewed with dependency changes. Installers are unsigned unless a release maintainer separately provides signing configuration.

## Submitting changes

Describe the concrete problem, resulting behavior, validation and remaining limits. Use fictional fixtures. Never include credentials, customer data, local databases or raw provider transcripts. Report security issues privately through GitHub's repository security advisory flow when available rather than posting exploit details in a public issue.
