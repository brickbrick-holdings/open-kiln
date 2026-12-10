"""Trusted provenance for nested MCP requests in this process."""
from contextvars import ContextVar


mcp_workspace_context: ContextVar[str | None] = ContextVar('open_kiln_mcp_workspace', default=None)
workflow_ancestry: ContextVar[tuple[str, ...]] = ContextVar('open_kiln_workflow_ancestry', default=())
workflow_draft_only: ContextVar[bool] = ContextVar('open_kiln_draft_only', default=False)
