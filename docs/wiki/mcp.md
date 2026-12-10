# Model Context Protocol

Open **MCP Connect** to copy the current workspace's client configuration. Self-hosted Open Kiln serves Streamable HTTP at `/mcp?workspace=WORKSPACE_ID`. For local stdio, run:

```shell
python -m open_kiln.mcp_server --workspace WORKSPACE_ID
```

In managed cloud, a paid or internal workspace owner/admin can issue a scoped key in Billing & MCP. Supply the bearer token to `https://kiln.brick-brick.org/mcp` using your client's secret settings.

Initialize, list tools, then call `list_datasets`, `preview_dataset_schema` or `list_object_types`. Workflow calls return run IDs. Action calls respect review policies. See the [HTTP API](/docs/api.md) for the authenticated workspace context endpoint.
