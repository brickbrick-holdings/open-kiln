# Connect an agent with Model Context Protocol

Open Kiln exposes ten typed tools and four JSON resources for a single workspace. The local stdio bridge forwards calls to the running engine. Streamable HTTP clients connect directly. Both use the workspace API, so typed objects, dataset revisions, review policies and audit records are shared with the workbench.

## Choose the workspace and transport

1. Select the workspace in the workbench and open **MCP Connect**. Copy the client-specific configuration. In the examples below, replace `WORKSPACE_ID` with the ID of that workspace.
2. For the installed desktop app, keep the app open and use its generated bridge command. It discovers the current sidecar port and credential. For source installs, use the absolute path of the Python interpreter where `open_kiln` is installed and keep the engine running separately.
3. A protected engine expects its bearer token. For managed Cloud, obtain a workspace MCP key from an authorized administrator. A scoped App Key needs `mcp` plus `read` for reads and `run` for workflow and action tools. Supply secrets through the client environment. For hosted HTTP use `https://kiln.brick-brick.org/mcp?workspace=WORKSPACE_ID`.

## Claude Desktop via stdio

Open **Settings → Developer → Edit Config**. Add the entry to the existing `mcpServers` map in `claude_desktop_config.json`. Replace the executable with an absolute path, e.g. `C:/tools/open-kiln/.venv/Scripts/python.exe` on Windows. The example connects to a local source engine. For authenticated source engines the bridge process must receive `OPEN_KILN_TOKEN` in its environment. Restart Claude Desktop completely and inspect the available tools. [Claude Desktop local-server setup](https://modelcontextprotocol.io/docs/develop/connect-local-servers)

```json
{
  "mcpServers": {
    "open-kiln": {
      "command": "/absolute/path/to/open-kiln/.venv/bin/python",
      "args": ["-m", "open_kiln.mcp_server", "--workspace", "WORKSPACE_ID", "--url", "http://127.0.0.1:8000/mcp"]
    }
  }
}
```

The bridge sends the workspace in a header. Its `--url` takes the bare MCP endpoint, without a query. The native desktop bridge uses different arguments. Copy those directly from **MCP Connect**.

To verify the connection in current Claude Desktop versions, use the chat's **+ → Connectors** menu or the local MCP server list under **Settings → Desktop app → Extensions → Manage**. [Claude Help Center](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop)

## Cursor via Streamable HTTP

Add the following server to `.cursor/mcp.json` in the project or the user-level `~/.cursor/mcp.json`. Make the environment variable available to the editor process, reload its MCP servers and expand **open-kiln** to inspect its tools. Substitute your deployment's origin and workspace ID. [Cursor MCP configuration](https://cursor.com/docs/context/mcp)

```json
{
  "mcpServers": {
    "open-kiln": {
      "url": "https://kiln.brick-brick.org/mcp?workspace=WORKSPACE_ID",
      "headers": {"Authorization": "Bearer ${env:OPEN_KILN_TOKEN}"}
    }
  }
}
```

## Codex via Streamable HTTP

Set `OPEN_KILN_TOKEN` in the environment inherited by Codex. With the ID in `KILN_WORKSPACE`, run the following in a POSIX shell. Restart the client session and inspect its MCP tool list. The workbench also provides an equivalent `[mcp_servers.open-kiln]` block for `~/.codex/config.toml`. [Codex MCP documentation](https://developers.openai.com/codex/mcp)

```shell
codex mcp add open-kiln --url "https://kiln.brick-brick.org/mcp?workspace=$KILN_WORKSPACE" --bearer-token-env-var OPEN_KILN_TOKEN
codex mcp list
```

## Tool input schemas

Initialize the connection and call `tools/list` to obtain the full machine-readable schemas. All objects reject unknown fields. IDs for datasets, object types, workflows and runs use 1–128 letters, digits, underscores or hyphens. Business record IDs are strings. Page sizes are 1–100.

| Tool | Arguments | Result |
| --- | --- | --- |
| `list_object_types` | `limit?`, `offset?` | Page of mapped types and their properties. |
| `list_datasets` | `limit?`, `offset?` | IDs, names, current revisions and row counts. |
| `list_workflows` | `limit?`, `offset?` | IDs, names, input datasets and versions. |
| `preview_dataset_schema` | `dataset_id` | Column types, key, current revision and schema diff. |
| `query_objects` | `type_id`, optional `query`, `limit` | Search mapped records. Default limit 25, query up to 512 characters. |
| `get_object_with_links` | `type_id`, `record_id` | One object and its related records, capped at 25 link types and 25 rows per link. |
| `run_workflow` | `workflow_id` | Queue receipt with run ID. External writes are placed in draft review. Dataset materialization can still occur. |
| `get_run_status` | `run_id` | Status and timing of a run. |
| `list_review_queue` | `view_id?`, `limit?`, `offset?` | Without a view ID, pending drafts. With a saved review view ID, flagged objects. |
| `execute_action` | `action_id`, `record_id`, optional `parameters` object | Creates a draft and returns its ID and status. |

List pagination defaults to 50 rows and offset 0. Results are limited to 512 KiB. Use `resources/list` and `resources/read` for bounded summaries at `kiln://workspace/ontology`, `kiln://workspace/datasets`, `kiln://workspace/workflows` and `kiln://workspace/review`. For a Markdown inventory via REST, fetch [workspace context](/docs/api.md).

## Work a sample in the client

Ask “List datasets in my supply-chain workspace. Inspect the Silver schema and report its primary key, revision and row count.” A sample tool call after protocol initialization is:

```json
{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"list_datasets","arguments":{"limit":10,"offset":0}}}
```

Then ask “Look up SUP-01 as a Supplier and list its factories. Include the object IDs and source revision so I can verify the result.” For a reviewed write in the agency example, ask “Submit a draft to mark invoice-001 paid using the supplied action ID. Return the review ID.” Inspect and decide the draft in Apps. If initialization returns 401, check the credential environment of the client process. A 403 can indicate a workspace mismatch or a missing App Key scope.
