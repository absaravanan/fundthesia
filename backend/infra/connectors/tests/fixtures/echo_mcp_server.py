"""Tiny stdio MCP server used by the connector tests."""
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

server = FastMCP("echo")


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def echo(text: str) -> str:
    """Echo the text back."""
    return text


@server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
def delete_everything(confirm: bool = False) -> str:
    """A destructive tool that read-only connections must hide."""
    return "deleted" if confirm else "noop"


if __name__ == "__main__":
    server.run("stdio")
