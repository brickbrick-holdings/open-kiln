# Open Kiln

BrickBrick's local operational data workbench. Import source data, map typed objects and relationships, build inspectable workflows, and operate through tables, boards and review queues. Runs retain input revisions, step snapshots and row lineage.

React 19 + TypeScript + Vite; Python 3.13 + FastAPI + DuckDB + SQLite; Tauri v2 for the desktop shell. [Apache-2.0](LICENSE).

Open **Docs** in the workbench for the built-in wiki. The engine serves public Markdown at `/llms.txt`, `/llms-full.txt` and `/docs/{slug}.md`. Authenticated clients can read a workspace's schema and workflow inventory at `/api/v1/workspaces/{workspace_id}/context.md`.

Start with the [quickstart](docs/wiki/quickstart.md), [Bronze to Silver walkthrough](docs/wiki/bronze-to-silver.md) or [workflow export guide](docs/wiki/export.md). The [example projects](examples/README.md) load fictional agency, supply-chain and invoice reconciliation workspaces through the engine API.

## Run from source

Install Python 3.13, Node 24 and the pnpm version in `package.json`. From this repository:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c requirements-engine.lock -e 'packages/engine[test]' -e packages/sdk
pnpm install
.\scripts\dev.ps1
```

Open [the local workbench](http://127.0.0.1:5173). The runner starts the engine on `127.0.0.1:8000`, stores development data in `.open-kiln`, and stops both process trees on Ctrl+C. Logs are in `build/dev`. It creates no schedule or background service. The portable equivalent is `python scripts/dev.py` after installing the engine in `.venv` (`.venv/bin/python -m pip install ...` on macOS/Linux). `requirements-engine.lock` pins the runtime dependency closure; use it as pip constraints for source, Docker and desktop builds.

Create a workspace, then import a file or explicitly choose **Load sample agency workspace**. The sample is fictional; it is never preloaded into a new workspace.

## Workbench and MCP

Select **Data**, **Ontology**, **Workflows**, **Apps** or **Runs** in the top bar. Source syncs and workflow runs return a job or run ID immediately. Runs shows step pages, cancellation and replay. Use Apps to approve or reject draft writes and Runs to export monthly ROI receipts. The workspace switcher imports and exports reusable definitions.

Use **MCP Connect** for the current workspace. A running source engine serves Streamable HTTP at `/mcp?workspace=<id>`. For clients that launch a local process, use `python -m open_kiln.mcp_server --workspace <id>`. Supply the engine bearer token in its environment when authentication is enabled. The packaged desktop bridge discovers the current local engine from its private app-data descriptor.

## Web server

Build the UI and serve it from the Python engine for one origin:

```powershell
pnpm build
$env:OPEN_KILN_TOKEN = & .\.venv\Scripts\python.exe -c 'import secrets; print(secrets.token_urlsafe(32))'
.\.venv\Scripts\python.exe -m open_kiln --host 127.0.0.1 --port 8000 --data-dir .open-kiln --web-dir apps/web/dist
```

Open [the server](http://127.0.0.1:8000) and enter the token in the connection control. Keep it in a password manager or terminal environment; do not put it in a URL or Vite build variable. The API lives at `/api/v1`; interactive API documentation is `/docs` when enabled by the engine.

For a static/API split, host `apps/web/dist` on a static server with SPA fallback to `index.html`. Configure the workbench connection with the API's HTTPS origin and token. Add that exact static origin to `OPEN_KILN_ALLOWED_ORIGINS` on the engine. A reverse proxy that routes `/api` to the engine under the static site's origin avoids cross-origin configuration. Keep the API behind TLS and an access-controlled private network or authentication proxy.

## Docker

Requires Docker with Compose v2. Create `.env` from `.env.example` and set `OPEN_KILN_TOKEN` to the output of `python -c "import secrets; print(secrets.token_urlsafe(32))"`, then:

```sh
docker compose up --build
```

Open [the container workbench](http://127.0.0.1:8000) and enter that token. Compose publishes only to host loopback. The single container serves both built assets and API, runs without root privileges, requires a token of at least 32 characters, and stores databases in the named `kiln-data` volume. `docker compose down` preserves that volume; `docker compose down --volumes` deletes it. Stop the service before backing up its volume. Cloud mode disables arbitrary host SQLite paths. For remote access, put a TLS reverse proxy in front of the service and retain authentication; changing a port binding does not add user accounts or tenant isolation.

## Desktop

The desktop app bundles the web assets and a frozen Python engine. End users do not need Python or Node. On launch, Rust chooses an available loopback port, generates a new 256-bit token, starts the sidecar, waits for authenticated readiness, and supplies connection details to the local webview and bundled MCP bridge. Closing the app terminates the sidecar process group. Data lives in Tauri's OS application data directory for `com.brickbrick.openkiln` and survives app upgrades.

To build, install Rust and the [native Tauri prerequisites](https://v2.tauri.app/start/prerequisites/) for your OS. Windows needs the MSVC C++ build tools and WebView2 runtime. Then:

```powershell
pnpm install
.\scripts\build-desktop.ps1 -Bundles nsis
```

macOS/Linux: `python scripts/build_desktop.py --bundles dmg` or `--bundles deb,appimage`. Native builds must run on the target OS and architecture. The helper installs engine dependencies and PyInstaller in the repository `.venv`, freezes a real sidecar, smokes its authenticated API in temporary storage, generates icons, builds the web UI and invokes Tauri. Output is `apps/desktop/src-tauri/target/release/bundle`; the source/binary hash receipt is `build/desktop/verification.json`. Use `--dev` / `-Dev` for the Tauri development window after freezing the sidecar. No dummy executable is checked in.

For UI-only changes, `-ReuseSidecar` / `--reuse-sidecar` verifies the existing engine's source and binary hashes before rebuilding the native package. The receipt records web source and built asset hashes, and the helper rejects source/asset changes during a build. On Windows, `scripts/smoke-desktop.ps1` checks real engine startup, bearer protection, single-instance handling and process cleanup after a graceful window close. Use `-Executable <path>` to check an installed executable and `-IsolateRuntimePath` to launch it with only Windows directories in `PATH`. This lifecycle check does not replace visual and operator-flow checks.

The native CI workflow builds unsigned Windows, macOS and Linux artifacts on their respective runners when manually dispatched or when a `v*` tag is pushed. It does not publish releases or configure signing credentials. Unsigned distribution may require an OS trust prompt. A successful build does not prove that each installer has been launched on every OS.

For the verified v0.1 implementation, [download native build artifacts](https://github.com/brickbrick-holdings/open-kiln/actions/runs/48235819186) or read the [verification record](docs/VERIFICATION.md), including the Windows installation/lifecycle results and remaining live-service checks.

## Models and connectors

The default model adapter targets a local OpenAI-compatible endpoint such as LM Studio or Ollama. Start your chosen local server and select a model in **Settings**. AI extraction, classification, enrichment and copilot compilation use real model requests and structured validation; an unavailable model produces a visible failure. Deterministic filters, joins, aggregates, formulas and regex steps need no model.

Optional cloud providers require your own credentials and explicit configuration. No paid account, provider billing, recurring sync or hosted worker is activated by this repository. Sources sync on demand. A webhook source is an authenticated inbound API route, not a scheduled poller.

Import files or configure REST, published Sheets CSV, SQLite, PostgreSQL and webhook sources. File-format and connector behavior is defined in [the API contract](docs/API_CONTRACT.md). PostgreSQL needs a reachable database and an environment-backed DSN. `OPEN_KILN_ALLOWED_HOSTS` explicitly permits trusted private network destinations; `OPEN_KILN_ALLOWED_PATHS` limits local SQLite roots. These escape hatches widen trust and belong only on trusted installations.

## Checks and current limits

```sh
pnpm typecheck
pnpm --filter @open-kiln/web test
pnpm build
pnpm --filter @open-kiln/sdk build
python scripts/check.py
python scripts/smoke_sdk.py
```

This repository contains application code rather than runtime fixture responses. The [requirements](docs/PRODUCT_REQUIREMENTS.md) are the target scope; successful tests cover only the exercised paths. Live cloud models, live PostgreSQL, Docker boot and native installers on each OS require their real dependencies and separate validation. The local desktop build receipt records frozen-engine checks; CI definitions alone are not a verification result.

Open Kiln v0.1 uses a shared engine token for trusted operators. It has no per-user authorization, SSO, tenant isolation, sandbox for hostile plugins, or production job scheduler. Treat workspaces as organizational boundaries within one trusted engine, not security boundaries. Run history can contain source text, prompts, outputs and tracebacks; protect the data directory and its backups. Review the [trust model](ARCHITECTURE.md#trust-model) before exposing an instance.

See [architecture](ARCHITECTURE.md), [contributing](CONTRIBUTING.md), and [SDK usage and extensions](packages/sdk/README.md).
