"""MCP (Model Context Protocol) client integration.

Each MCP server runs as a separate process. On API startup we connect to
all configured servers via `langchain-mcp-adapters` and merge their
exposed tools into the global tool registry the agent consumes."""
