# Workbench

The top instrument bar routes between Data, Ontology, Workflows, Apps and Runs. The public UI uses the shared engine API. Managed cloud injects its account drawer and auth transport at deployment.

Run `pnpm --filter @open-kiln/web test`, `pnpm --filter @open-kiln/web typecheck` and `pnpm build` from the repository root. Use `pnpm --filter @open-kiln/web dev` for Vite with a running engine.

- Use the session-aware API client, semantic controls, accessible names and stable data-kiln attributes.
- Keep provider keys out of browser storage and the read-only automation helper.
- Use `open-kiln:open-billing` for quota actions. Preserve the local and Tauri flows when adding hosted integrations.
- Docs renders the same Markdown fetched by external clients.
