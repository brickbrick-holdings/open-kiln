# Architecture

The operator works in one workspace: source data becomes versioned datasets, datasets map to ontology object types, workflows transform rows, and operator views expose objects and configured actions. Each run records which input and workflow versions it used.

```mermaid
flowchart LR
    Sources[Files and external sources] --> Engine[FastAPI execution engine]
    Web[React operator UI] -->|Authenticated v1 API| Engine
    SDK[TypeScript or Python client] -->|Same v1 API| Engine
    Engine --> Metadata[SQLite metadata and run history]
    Engine --> Data[DuckDB analytical data and revisions]
    Engine --> Models[Explicitly configured model endpoint]
    Desktop[Tauri Rust shell] -->|Launch and stop| Engine
    Desktop -->|Embed| Web
```

## Runtime boundaries

`apps/web` is the shared web and desktop UI. It calls the contract in `docs/API_CONTRACT.md`; it does not read database files. Source development uses a Vite API proxy. A deployment serves the built UI from the engine or places a static host in front of the API.

`packages/engine` owns workspace identity, connector validation, dataset revisions, ontology mappings, workflow validation/execution, provider calls, snapshots and replay. SQLite stores metadata and audit information; DuckDB handles analytical data. The source CLI accepts explicit host, port, data and web directories. Persistent storage belongs to that engine, so desktop and web do not maintain competing copies.

`apps/desktop` embeds the built UI with Tauri v2. Its Rust shell launches only the bundled engine via the shell plugin. No shell execution permission is granted to JavaScript. The shell reserves an ephemeral loopback port, generates a random token in memory, launches a process group/job object and waits for health plus authenticated workspace access. It also requires unauthenticated access to fail. This catches a port collision instead of silently trusting the wrong local service. Startup errors retain a bounded redacted log tail. App exit kills the process group; dropping its handle also kills the sidecar.

The engine is a native PyInstaller executable named using Tauri's target triple convention. `scripts/build_desktop.py` runs on each target OS. It bundles engine package data, smokes the frozen binary in a temporary directory, records source hashes, and then builds the installer. Data uses Tauri's `app_data_dir()` for the application identifier rather than the executable directory. See the official [sidecar guide](https://v2.tauri.app/develop/sidecar/) and [path API](https://docs.rs/tauri/latest/tauri/path/struct.PathResolver.html#method.app_data_dir).

## Data, execution and replay

Dataset revisions are immutable inputs. Rows carry inspectable `_lineage` references; user input cannot forge that metadata. Object definitions map typed properties onto source columns and retain definition versions. Links use explicit keys or configured fuzzy matching. Actions restrict allowed properties or invoke an explicit workflow/webhook, with an audit receipt.

A workflow is a DAG of nodes with declared inputs and bounded configuration. The server validates node types, config, references and acyclicity. Deterministic nodes operate on rows. Formula expressions use a restricted grammar; SQL/Python strings are not an arbitrary execution feature. Preview suppresses external side effects. Real execution records input/output snapshots, counts, timing and failures for every attempted step. AI nodes validate structured output and record provider/model/prompt/usage information in protected run data.

Historical replay pins stored input/workflow revisions and uses recorded AI/HTTP outputs. It suppresses repeated mutations. A requested fresh run can make new external calls and produce different results. Never equate a replayed result with a new external request.

## Deployment

The Docker image builds assets with Node, installs the Python engine, then runs a non-root runtime container that serves one origin. Its entrypoint rejects missing/short tokens before binding to all container interfaces. Compose binds only host loopback and mounts a named data volume. Authentication is separate from network binding. Cloud mode disables host SQLite source paths. There is no scheduler or background poller: source sync is user/API initiated.

An optional static/API deployment uses an explicit API origin and an exact engine CORS allowlist. Keep TLS termination and any organization login proxy outside the engine. Start one engine process per data directory; do not mount one mutable local database volume into several API replicas. Stop the engine for a consistent filesystem backup, and test restore before using real operational data.

## Trust model

One configured bearer token grants access to the whole engine. Workspaces prevent accidental reference mixing through ownership checks; they do not authenticate separate tenants. A hosted organization must add a suitable identity/access layer and isolate engines/storage as needed. The desktop app uses a new per-launch token and shares it with the bundled stdio bridge through a user-local app-data descriptor removed on exit. Browser tokens remain in the UI's in-memory connection state. Do not bake secrets into public frontend assets.

Source operators can import sensitive data and send it to configured connector/model destinations. The engine blocks private network destinations by default and checks source URLs; explicit `OPEN_KILN_ALLOWED_HOSTS` entries grant trusted destinations additional reach. A local model adapter has its separate loopback use case. Setting an allowlist is an administrator trust decision, not a tenant privilege. Do not allow arbitrary untrusted users to choose a destination on an engine with broad network access. Apply network egress restrictions as another boundary when hosting.

Trusted desktop/source mode permits local SQLite source files; set `OPEN_KILN_ALLOWED_PATHS` to narrow access to selected roots. Hosted cloud mode forbids arbitrary filesystem paths. Imported database files remain data to parse. Neither this protection nor a container makes third-party parsers a hostile-file sandbox. Keep dependencies updated and avoid exposing an unbounded public ingestion endpoint.

Model output is untrusted input. Validate schemas and inspect compiled workflow steps before running them. External workflow requests and actions may send data or mutate operational objects; preview and historical replay must not repeat those effects. A failed external request stays failed rather than being replaced with a fabricated result.

Protect the data directory: snapshots, prompts, source rows and error traces can contain confidential content. Provider keys belong in protected environment/settings storage and must be redacted from API responses and exports. Bearer authentication, CORS and CSP are individual layers; they do not supply audit retention policy, encrypted disks, per-user permissions, rate limits, or a complete production security program.

## Extension boundaries

Use `packages/sdk` for client-side importers and integrations. Add an engine connector or node only through reviewed source changes with configuration validation, URL/path policy, row lineage and replay behavior. There is no runtime arbitrary plugin loader. The [SDK extension guide](packages/sdk/README.md#extension-points) explains the contract.
