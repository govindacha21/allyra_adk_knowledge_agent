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


def create_mcp_toolset(user_id: str, allowed_providers: list = None) -> MCPToolset:
    """
    Create an MCP Toolset for a specific user using Composio streaming connection.
    
    Args:
        user_id: The user ID to create the toolset for
        allowed_providers: Optional list of allowed provider names (e.g., ['google drive', 'onedrive']).
                         If provided, only these providers' toolkits will be included in the MCP session.
                         If None, all registered toolkits will be used.
        
    Returns:
        MCPToolset: Configured MCP toolset for the user
    """
    composio = get_composio_client()
    
    # Create Composio session
    print(f"[Composio] Creating MCP session for user: {user_id}")
    
    # Map provider names directly to Composio toolkit format (lowercase, no spaces/underscores)
    # Composio expects: 'googledrive', 'onedrive', 'sharepoint'
    provider_to_composio_toolkit = {
        'google drive': 'googledrive',
        'onedrive': 'onedrive',
        'one drive': 'onedrive',
        'sharepoint': 'sharepoint',
        'share point': 'sharepoint',
    }
    
    # Determine which toolkits to include
    if allowed_providers:
        # Normalize provider names and map directly to Composio toolkit format
        normalized_allowed = [p.lower().strip() for p in allowed_providers]
        composio_toolkits = []
        for provider in normalized_allowed:
            toolkit = provider_to_composio_toolkit.get(provider)
            if toolkit and toolkit not in composio_toolkits:
                composio_toolkits.append(toolkit)
            elif not toolkit:
                # Fallback: normalize the provider name to Composio format
                fallback_toolkit = provider.lower().replace(' ', '').replace('_', '')
                if fallback_toolkit not in composio_toolkits:
                    composio_toolkits.append(fallback_toolkit)
        
        print(f"[Composio] Filtering to allowed providers only: {allowed_providers} -> Composio toolkits: {composio_toolkits}")
    else:
        # Get all registered cloud storage toolkits (excludes Outlook, Calendar, etc.)
        registered_toolkits = get_all_toolkits()
        # Filter out non-Composio toolkits (like GEMINI_FILE_SEARCH which is our RAG tool)
        filtered_toolkits = [tk for tk in registered_toolkits if tk not in ['GEMINI_FILE_SEARCH']]
        # Normalize to lowercase for Composio
        composio_toolkits = [tk.lower() for tk in filtered_toolkits]
        print(f"[Composio] Using all registered toolkits: {filtered_toolkits} -> Composio: {composio_toolkits}")
    
    if hasattr(composio, 'create'):
        # Pass toolkits to restrict to only registered tools (cloud drives only)
        session = composio.create(user_id=user_id, toolkits=composio_toolkits)
    else:
        session = composio.tool_router.create(
            user_id=user_id,
            toolkits=composio_toolkits
        )
    
    # Extract MCP URL and headers from session
    if hasattr(session.mcp, 'url') and hasattr(session.mcp, 'headers'):
        session_url = session.mcp.url
        headers = session.mcp.headers or {}
    else:
        session_url = session.mcp if isinstance(session.mcp, str) else str(session.mcp)
        headers = {}
    
    # Add API key to headers if not present
    if "x-api-key" not in headers:
        headers["x-api-key"] = COMPOSIO_API_KEY
    
    print(f"[Composio] ✅ MCP session created")
    print(f"[Composio] Toolkits: {', '.join(get_all_toolkits())}")
    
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
