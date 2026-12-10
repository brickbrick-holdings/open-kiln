# Self-hosting

Use Python 3.13 and the repository's pinned pnpm version. Activate a virtual environment, then run:

```shell
python -m pip install -c requirements-engine.lock -e "packages/engine[test]"
pnpm install --frozen-lockfile
python scripts/dev.py
```

Open the workbench at `http://127.0.0.1:5173`. The engine uses SQLite metadata and DuckDB revisions. Run one engine per local data directory. For a network deployment, configure `OPEN_KILN_TOKEN`, allowed hosts/origins, and persistent storage following the repository README. The Tauri desktop app bundles its own engine.

Set the provider, model and base URL in Settings. DeepSeek uses JSON object responses and validates them locally. OpenRouter models must support the requested structured output. Local SQLite settings can contain manually entered provider keys; protect the data directory.
