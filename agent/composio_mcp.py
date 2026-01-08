"""
Tool configuration and setup for the agent.
"""

from composio import Composio
from google.adk.tools.mcp_tool.mcp_toolset import MCPToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StreamableHTTPConnectionParams
from config.config import COMPOSIO_API_KEY
from tools.registry import get_all_toolkits

_composio_client: Composio | None = None


def get_composio_client() -> Composio:
    """Get or create the Composio client instance."""
    global _composio_client
    if _composio_client is None:
        _composio_client = Composio(api_key=COMPOSIO_API_KEY)
    return _composio_client


def create_mcp_toolset(user_id: str) -> MCPToolset:
    """
    Create an MCP Toolset for a specific user using Composio streaming connection.
    
    Args:
        user_id: The user ID to create the toolset for
        
    Returns:
        MCPToolset: Configured MCP toolset for the user
    """
    composio = get_composio_client()
    
    # Create Composio session (similar to reference: composio.create())
    # Try composio.create() first, fallback to tool_router.create()
    if hasattr(composio, 'create'):
        session = composio.create(user_id=user_id)
    else:
        session = composio.tool_router.create(
            user_id=user_id,
            toolkits=get_all_toolkits()
        )
    
    # Extract MCP URL and headers from session (like reference: session.mcp.url, session.mcp.headers)
    if hasattr(session.mcp, 'url') and hasattr(session.mcp, 'headers'):
        # New format: session.mcp has url and headers attributes
        session_url = session.mcp.url
        headers = session.mcp.headers or {}
    else:
        # Fallback: session.mcp is a string URL
        session_url = session.mcp if isinstance(session.mcp, str) else str(session.mcp)
        headers = {}
    
    # Add API key to headers if not present
    if "x-api-key" not in headers:
        headers["x-api-key"] = COMPOSIO_API_KEY
    
    # Create MCP Toolset with streaming connection
    return MCPToolset(
        connection_params=StreamableHTTPConnectionParams(
            url=session_url,
            headers=headers,
        ),
    )


def get_available_toolkits() -> list[str]:
    """Get list of all available toolkit slugs."""
    return get_all_toolkits()
