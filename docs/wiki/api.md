# API reference

Use the deployment's identity or bearer token for protected routes. Workspace keys may restrict which workspace and operations you can access.

- `GET /api/v1/health` returns service status.
- `GET /api/v1/workspaces/{w}/context.md` returns a Markdown inventory of workspace schemas, definitions, workflows and review counts.
- `GET /api/v1/workspaces/{w}/datasets` lists datasets and schemas.
- `POST /api/v1/workspaces/{w}/ingest/file` accepts one multipart file per request.
- `GET /api/v1/workspaces/{w}/ontology` lists object types, link types and actions.
- `POST /api/v1/workspaces/{w}/workflows/{id}/run` starts execution; poll `GET /api/v1/workspaces/{w}/runs/{id}`.
- `GET /api/v1/workspaces/{w}/reviews` lists pending decisions.
- `GET /api/v1/workspaces/{w}/workflows/{id}/export?format=json` downloads a saved workflow.

For public documentation use `/llms.txt`, `/llms-full.txt` or `/docs/{slug}.md`. See the self-hosted engine's `/openapi.json` for parameter schemas.

## Browser scripting

The Workbench exposes `window.__OPEN_KILN__` after React mounts. Scripts can keep a reference while moving between stages.

| Method | Result |
| --- | --- |
| `listStages()` | A frozen array containing `data`, `ontology`, `workflows`, `apps`, and `runs` in navigation order. |
| `getState()` | A frozen snapshot with `stage`, `workspaceId`, `ready` and `busy`. The stage is `null` in Docs or before a workspace is selected. The workspace ID is `null` when no workspace is selected. `ready` indicates that workspace discovery has settled, and `busy` tracks submitted Workbench actions. |
| `navigate(stage)` | Requests navigation to a listed ID through the UI router. Returns `true` when accepted or `false` for an unknown stage or unavailable workspace. Wait for the destination before interacting with its controls. |

This Playwright example opens Workflow Studio.

```ts
await page.waitForFunction(() => Boolean(window.__OPEN_KILN__?.getState().workspaceId));
await page.evaluate(() => window.__OPEN_KILN__!.navigate("workflows"));
await page.locator('main[data-kiln-stage="workflows"]').waitFor();
await page.locator('[data-kiln-action="new-workflow"]').click();
```

Scope controls to their stage or dialog using `data-kiln-stage` and `data-kiln-entity`. Use `data-kiln-action` or a role and accessible name to choose a control. Collections expose item IDs through `data-kiln-id`. Data table rows carry their one-based source row number in `data-kiln-row`, including the page offset. The helper exposes navigation state only.
