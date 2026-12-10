# Working on Open Kiln

The Python FastAPI engine, TypeScript client and React workbench are shared by the local, desktop, Docker and hosted editions. Keep hosted authentication and billing in the private repository. The engine factory accepts an injected store, auth middleware, AI hook and extra routers.

- Install JavaScript dependencies with `pnpm install --frozen-lockfile` and engine dependencies with `python -m pip install -c requirements-engine.lock -e "packages/engine[test]"`.
- Run `python -m pytest packages/engine/tests`, `pnpm --filter @open-kiln/web test` and `pnpm build`.
- Public reference pages are authored in `docs/wiki` and packaged into wheels and desktop builds. Use `/llms.txt` for their index.
- Preserve workspace boundaries, immutable revisions, user review policies and provider-key redaction. Keep example data fictional.

See the engine and web AGENTS files before changing their contracts.
