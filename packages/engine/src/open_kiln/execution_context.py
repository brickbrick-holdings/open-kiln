"""Trusted provenance for nested MCP requests in this process."""
from contextvars import ContextVar


mcp_workspace_context: ContextVar[str | None] = ContextVar('open_kiln_mcp_workspace', default=None)
