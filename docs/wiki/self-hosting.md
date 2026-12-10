# Self-hosting the engine and workbench

One OSS engine owns one local data directory. It stores definitions, audit records, settings and cache metadata in `metadata.sqlite`. Immutable dataset revisions and run snapshots live in `datasets.duckdb`. A PostgreSQL source can feed this store. A hosted multi-tenant implementation can inject a different `StoreProtocol` into `create_app`. The stock Compose service uses the local store.

## Develop from source

Use Python 3.13, Node 24 and the pnpm version in `package.json`. From the checkout, create and activate a virtual environment. In POSIX shell:

```shell
python -m venv .venv
. .venv/bin/activate
python -m pip install -c requirements-engine.lock -e "packages/engine[test]" -e packages/sdk
pnpm install --frozen-lockfile
python scripts/dev.py
```

On Windows activate `.\.venv\Scripts\Activate.ps1` in PowerShell. The workbench starts at `http://127.0.0.1:5173` and the engine at `http://127.0.0.1:8000`. For a single-origin server run `pnpm build`, then `python -m open_kiln --host 127.0.0.1 --port 8000 --data-dir .open-kiln --web-dir apps/web/dist`.

## Deploy with Docker Compose

Clone the repository, review `docker-compose.yml` and create its private `.env` from `.env.example`. Use a cryptographically random bearer token, at least 32 characters. The snippet creates a fresh file with owner-only access in a POSIX shell. It stops if `.env` already exists.

```shell
python -c 'import os,secrets; f=os.fdopen(os.open(".env",os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"w"); f.write("OPEN_KILN_TOKEN="+secrets.token_urlsafe(32)+"\n"); f.close()'
docker compose up --build -d
docker compose ps
curl -fsS http://127.0.0.1:8000/api/v1/health
```

Compose publishes to loopback, drops Linux capabilities, disables privilege escalation and mounts `kiln-data` at `/data`. Put a TLS reverse proxy in front of the loopback listener for remote users. Forward streaming HTTP at `/mcp` as well as `/api` and static files. Set `OPEN_KILN_SERVER_HOSTS` inside the engine for the public MCP hostname. When UI and API use separate origins, set `OPEN_KILN_ALLOWED_ORIGINS` to the exact trusted UI origins. Pass additional environment variables explicitly through your Compose deployment file. The shared bearer token grants instance access, so give it only to trusted operators.

To back up, stop the engine and snapshot or copy the entire volume together, including both database files and sidecars. Restore into a separate volume and verify that the dataset revisions and a historical run are readable before switching traffic. Keep volumes when bringing the service down. Keep secrets and backups outside the repository and use encryption at rest where appropriate.

## Connect PostgreSQL or another source

In **Data → Connect source**, select PostgreSQL, enter the table (for example `public.shipments`), and provide a DSN reference such as `KILN_SHIPMENTS_DSN`. Set that environment variable in the engine process to a `postgresql://` URI with an explicit host and verified TLS appropriate to your database. Use a read-only role with SELECT access to the desired table. In a managed workspace use Workspace Secrets for the reference. Run **Sync** and inspect the job and resulting revision.

```json
{"name":"Shipments","kind":"postgres","config":{"dsn_env":"KILN_SHIPMENTS_DSN","table":"public.shipments","primary_key":"shipment_id","mode":"upsert"}}
```

The source reader limits results to 100,000 rows and rejects unsupported DSN host overrides. REST and published Sheets CSV can also feed a dataset. Private destination hosts require explicit `OPEN_KILN_ALLOWED_HOSTS` entries. Keep that list limited to the intended destinations. Docker's cloud-mode boundary disables arbitrary SQLite host paths. A one-table SQLite file can still be uploaded. For a trusted local source installation, use `OPEN_KILN_ALLOWED_PATHS` to bound SQLite connector roots.

## Use a local model

1. In LM Studio's Developer tab start the local server and load a model that supports structured output. Its common OpenAI-compatible base URL is `http://127.0.0.1:1234/v1`. For Ollama, start its local service with an installed model and use `http://127.0.0.1:11434/v1`. [LM Studio server](https://lmstudio.ai/docs/developer/core/server) · [Ollama OpenAI compatibility](https://docs.ollama.com/openai)
2. From the engine host, inspect the served model IDs. Choose that exact ID in workspace AI settings with provider `local`.
3. Run a one-row classification workflow. Inspect schema validation, usage and the error or result in Runs. A reachable server and an installed model are both required.

```shell
curl -fsS http://127.0.0.1:1234/v1/models
curl -fsS http://127.0.0.1:11434/v1/models
```

Container loopback refers to the container. For a model on the Docker host, configure a host address that resolves from the container, allow the specific private host, and protect the model endpoint from public access. Source engines can read `OPEN_KILN_AI_PROVIDER`, `OPEN_KILN_AI_BASE_URL` and `OPEN_KILN_AI_MODEL` for their defaults. Provider environment keys include `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY` and `OPENROUTER_API_KEY`. Treat the local settings store and AI traces as sensitive. Keep production credentials out of client builds, URLs and shared example configs.

## Operate scheduled workflows

Keep the engine service running to process ingest and cron triggers. The supplied Compose restart policy is `no`. If your deployment must recover after a reboot, configure and verify service supervision on its persistent host. A single writable DuckDB directory belongs to one engine process. Multi-worker deployment requires a compatible shared store and distributed scheduler coordination. [Workflow triggers and run receipts](/docs/workflows.md)
