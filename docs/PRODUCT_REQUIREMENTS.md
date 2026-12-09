# Project: Brick & Brick Open Kiln (Open-Source Ontology, Ingestion & AI Workflow Workbench)

## 1. Objective & Product Definition
Build **Open Kiln** for **Brick & Brick**, an open-source, local-first + cloud-deployable operational data & AI workflow platform modeled after Palantir Foundry/AIP (and composable data workbenches like OpenKiln).

It must run identically as:
1. **A Web Application** (deployable via Docker / self-hosted Node+Python server or static+API split).
2. **A Launchable Desktop Application** (packaged cross-platform desktop binary via Tauri v2, bundling the local backend runtime so operators can double-click to launch with zero terminal setup).

**Target Users:** Non-technical agency operators and client teams who need to ingest messy data, map it into a clean typed Ontology (Entities, Links, Actions), wire deterministic + LLM-assisted pipelines, and run auditable workflows without writing Python or SQL—while giving engineers full code/CLI/API escape hatches.

---

## 2. GitHub Repository, Permissions & Git Identity Workflow (EXECUTE FIRST)
Before writing application code, configure the repository and Git credentials strictly as follows using `gh` CLI and `git`:

1. **Create Repo Under the Organization:**
   - Check authenticated `gh` accounts (`gh auth status`) and verify access to the Brick & Brick GitHub organization (check `brick-brick`, `BrickBrick`, or list orgs via `gh org list`).
   - Create a new public repository named `open-kiln` under the Brick & Brick organization account (`gh repo create <brick-brick-org>/open-kiln --public --description "Open-source operational ontology, data ingestion, and bespoke AI workflow workbench by Brick & Brick."`).
2. **Grant Admin Access to Personal Account (`abhikhur27`):**
   - Add personal GitHub user `abhikhur27` as an outside collaborator / admin on `<brick-brick-org>/open-kiln` via GitHub API:
     `gh api -X PUT /repos/<brick-brick-org>/open-kiln/collaborators/abhikhur27 -f permission=admin`
3. **Configure Local Git & `gh` Auth for Personal Commits:**
   - Clone `<brick-brick-org>/open-kiln` locally.
   - Switch active `gh` CLI user to `abhikhur27` (`gh auth switch --user abhikhur27` if both accounts are logged in, or verify `gh api user -q .login` returns `abhikhur27`).
   - Set repository-local Git identity so **all initial and future commits** are authored and pushed by `abhikhur27`:
     ```bash
     git config user.name "abhikhur27"
     git config user.email "abhikhur27@users.noreply.github.com" # or existing global email for abhikhur27
     ```
   - Verify with `git config --list --local` and push an initial `README.md` + `LICENSE` (Apache-2.0) commit from `abhikhur27` to confirm permissions work end-to-end.

---

## 3. Strict UI/UX & Visual Design Constraints ("Zero AI Slop")
You must reject generic SaaS / AI landing page tropes entirely:
- **FORBIDDEN:**
  - Marketing hero sections, taglines, "Welcome to...", or explanatory marketing subtitles.
  - Neon purple/blue gradients, glassmorphism blur cards, floating drop-shadow cards, or pill-shaped (`rounded-full`) CTA buttons.
  - Decorative illustrations, fake metrics, or dummy "Coming Soon" tabs.
- **REQUIRED AESTHETIC (Tactile Editorial & Instrument Precision):**
  - Open directly into the **active workspace / project switcher** (with an optional 1-click "Load Sample Agency Workspace" seed).
  - Visual language inspired by **Linear, Mini Metro, A24 production books, and high-craft Swiss technical manuals**: crisp `1px solid` hairline borders, flat warm-paper or matte-slate surfaces (`#FAF9F6` light / `#111214` dark), monospace tabular data (`JetBrains Mono` / `IBM Plex Mono`) paired with clean grotesk UI type (`Inter` / `Geist`), and restrained Brick & Brick accent (`#D94E28` brick orange) used strictly for active states, primary execution triggers, and live pipeline edges.
  - **Self-Explanatory Operator UX:** Every screen must make data lineage obvious at a glance. Show live row counts, schema diffs, last-run timestamps, and exact input -> transform -> output previews inline. Non-technical operators interact via structured forms, visual column mappers, and natural-language-to-pipeline steps that compile into inspectable, deterministic JSON/SQL/Python steps.

---

## 4. Technical Architecture (Must Work End-to-End, Zero Mocks)

### Stack
- **Monorepo (`pnpm` workspaces):**
  - `apps/web`: React 19 + TypeScript + Vite + Tailwind CSS + TanStack Table + React Flow (`@xyflow/react`) for DAG/Ontology graph views.
  - `apps/desktop`: **Tauri v2** wrapper that embeds `apps/web` and spawns/manages the local Python/Node backend sidecar automatically on launch, storing data in OS app-data (`~/.open-kiln/`).
  - `packages/engine`: **Python 3.13 + FastAPI + DuckDB + SQLite** execution engine.
    - **DuckDB** for zero-config, high-speed local analytical ingestion, joins, and transforms across CSV, JSON, Parquet, SQLite, Postgres, Google Sheets/REST APIs, and webhooks.
    - **SQLite** for workspace metadata, Ontology definitions (Object Types, Properties, Link Types, Action Types), workflow DAGs, run logs, and versioned snapshots.
    - **LLM / AI Runtime Adapter:** Pluggable provider layer supporting **local OpenAI-compatible endpoints (LM Studio / Ollama at `localhost:1234/v1`)** by default for zero-cost local inference, plus optional Anthropic/OpenAI/Gemini API keys via `.env` or UI settings. Every AI step enforces **Pydantic structured outputs** and logs prompt, model, latency, token count, and row-level lineage.

### Core Functional Modules (All 5 Must Be Fully Implemented & Wired)
1. **Connectors & Ingestion (`/ingest`):**
   - Working local file drop (CSV, JSON, JSONL, Excel `.xlsx`, Parquet), REST API / Webhook poller, and PostgreSQL/SQLite connector.
   - Automatic schema inference, type casting, primary key detection, and incremental sync state.
   - Live tabular preview of raw ingested datasets.
2. **Ontology Studio (`/ontology`):**
   - Visual + table editor to map raw ingested tables into **Object Types** (e.g., `Client`, `Campaign`, `Invoice`, `Shipment`), define typed properties, and establish **Link Types** (1:1, 1:N, M:N foreign-key or fuzzy-matched relations).
   - Interactive **Object Explorer**: non-technical operators can search, filter, inspect linked records across relationships, and trigger **Actions** (mutating properties or firing webhooks/workflows with an audit trail).
3. **Pipeline & Bespoke AI Workflow Builder (`/workflows`):**
   - Directed Acyclic Graph (DAG) canvas + linear step-list toggle (so non-technical users can edit steps like a clean checklist while seeing the live node graph).
   - Built-in deterministic nodes: `Filter`, `Join`, `Group/Aggregate`, `Formula/Regex`, `HTTP Request`, `Write to Ontology Object`.
   - Built-in AI nodes (with strict schema enforcement & row-level caching):
     - `AI Extract & Structure` (unstructured text/PDF/emails -> typed JSON columns)
     - `AI Classify / Route` (deterministic enum classification with confidence score & human-review threshold)
     - `AI Enrich / Draft` (row-aware synthesis using linked Ontology context)
   - **Operator Copilot Bar:** Natural-language prompt input ("Group invoices by client, flag overdue > 30 days, and draft a follow-up summary") that generates valid, inspectable workflow nodes—never opaque black-box execution.
4. **Operator Apps / Views (`/apps`):**
   - Auto-generated, clean operational interfaces bound directly to Ontology Object Types and Actions (e.g., triage queue for low-confidence AI classifications, client intake board, live operational table) so non-technical staff never have to touch the DAG builder to run daily operations.
5. **Audit Log & Reproducibility (`/runs`):**
   - Deterministic run history with step-by-step input/output row snapshots, diff viewer, error stack traces, and 1-click replay.

---

## 5. Repository Structure & Deliverables
Organize the repo cleanly for open-source contributors and agency deployments:
```text
open-kiln/
├── apps/
│   ├── web/                 # React + TypeScript operator & builder UI
│   └── desktop/             # Tauri v2 desktop app config, Rust shell & sidecar bundler
├── packages/
│   ├── engine/              # FastAPI + DuckDB + Pydantic AI workflow execution engine
│   └── sdk/                 # TypeScript & Python client SDK for custom Brick & Brick plugins
├── examples/
│   └── agency-ops-seed/     # Real sample CSVs + pre-built Ontology & AI triage workflow
├── docker-compose.yml       # Single-command self-hosted web deployment (`docker compose up`)
├── scripts/
│   ├── dev.ps1              # Windows 1-command dev runner (starts engine + web concurrently)
│   └── build-desktop.ps1    # Builds standalone Tauri desktop installer + bundled engine
├── ARCHITECTURE.md          # Clear technical & operator mental model
└── README.md                # Crisp setup instructions (Web, Docker, Desktop) with zero fluff