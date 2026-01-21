"""
Tool configuration and setup for the agent.
"""

from composio import Composio
from google.adk.tools.mcp_tool.mcp_toolset import MCPToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StreamableHTTPConnectionParams
from config.config import COMPOSIO_API_KEY
from tools.registry import get_all_toolkits, get_all_toolkit_objects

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
    
    # Map provider names to registry toolkit names
    # The registry has the actual toolkit identifiers: 'googledrive', 'ONE_DRIVE', 'SHARE_POINT'
    provider_to_tool_name = {
        'google drive': 'Google Drive',
        'onedrive': 'OneDrive',
        'one drive': 'OneDrive',
        'sharepoint': 'SharePoint',
        'share point': 'SharePoint',
    }
    
    # Get all toolkit objects to look up actual toolkit slugs from registry
    all_toolkit_objects = get_all_toolkit_objects()
    tool_name_to_toolkit = {obj['tool_name']: obj['toolkit'] for obj in all_toolkit_objects}
    
    # Determine which toolkits to include
    if allowed_providers:
        # Normalize provider names and look up toolkit slugs from registry
        normalized_allowed = [p.lower().strip() for p in allowed_providers]
        composio_toolkits = []
        for provider in normalized_allowed:
            # Map provider name to tool name
            tool_name = provider_to_tool_name.get(provider)
            if tool_name:
                # Look up the actual toolkit slug from registry
                toolkit_slug = tool_name_to_toolkit.get(tool_name)
                if toolkit_slug and toolkit_slug not in composio_toolkits:
                    composio_toolkits.append(toolkit_slug)
            else:
                # Fallback: try to find by matching tool_name (case-insensitive)
                for tool_name, toolkit_slug in tool_name_to_toolkit.items():
                    if tool_name.lower() == provider and toolkit_slug not in composio_toolkits:
                        composio_toolkits.append(toolkit_slug)
                        break
        
        print(f"[Composio] Filtering to allowed providers only: {allowed_providers} -> Registry toolkits: {composio_toolkits}")
    else:
        # Get all registered cloud storage toolkits (excludes Outlook, Calendar, etc.)
        registered_toolkits = get_all_toolkits()
        # Filter out non-Composio toolkits (like GEMINI_FILE_SEARCH which is our RAG tool)
        composio_toolkits = [tk for tk in registered_toolkits if tk not in ['GEMINI_FILE_SEARCH']]
        print(f"[Composio] Using all registered toolkits: {composio_toolkits}")
    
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
