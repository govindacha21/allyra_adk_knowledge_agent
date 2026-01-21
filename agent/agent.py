"""
Agent creation and management.

Following Google ADK best practices, this module handles agent instantiation
using separated prompts and tools configuration.
"""

from google.adk.agents import Agent
from .composio_mcp import create_mcp_toolset
from .prompts import get_system_instruction, get_agent_description, get_agent_name

# Import the factory function for user-bound tools (NOT the module-level tools)
from tools.gemini_rag import create_rag_tools_for_user

# Cache for agents per user_id
_agent_cache: dict[str, Agent] = {}

# Agent model configuration
AGENT_MODEL = "gemini-2.5-flash"


def get_agent_for_user(user_id: str, allowed_providers: list = None) -> Agent:
    """
    Get or create an agent for a specific user_id.
    
    Agents are cached per user_id to avoid recreating them. Each user gets
    their own agent instance with isolated tool sessions AND user-bound RAG tools.
    
    The RAG tools (search_knowledge_base, index_document_to_knowledge_base) are
    created with user_id pre-bound, so the LLM doesn't need to ask for user_id.
    
    Args:
        user_id: The user ID to create/get agent for
        allowed_providers: Optional list of allowed provider names (e.g., ['google drive', 'onedrive']).
                          If provided, the agent will only mention/connect to these providers.
        
    Returns:
        Agent: Configured Google ADK Agent for the specified user_id
    """
    # Create cache key that includes allowed_providers to ensure correct prompt
    cache_key = f"{user_id}_{hash(tuple(sorted(allowed_providers or [])))}"
    
    # Return cached agent if exists
    if cache_key in _agent_cache:
        print(f"[Agent] Using cached agent for user: {user_id}")
        return _agent_cache[cache_key]
    
    print(f"[Agent] Creating new agent for user: {user_id}")
    if allowed_providers:
        print(f"[Agent] Allowed providers: {allowed_providers}")
    
    # Create MCP toolset for this user with allowed providers
    print(f"[Agent] Initializing Composio MCP Toolset...")
    mcp_toolset = create_mcp_toolset(user_id=user_id, allowed_providers=allowed_providers)
    if allowed_providers:
        print(f"[Agent] ✅ MCP Toolset ready (restricted to: {', '.join(allowed_providers)})")
    else:
        print(f"[Agent] ✅ MCP Toolset ready (Google Drive, OneDrive, SharePoint)")
    
    # Create user-bound RAG tools (user_id is pre-bound, hidden from LLM)
    print(f"[Agent] Creating user-bound RAG tools...")
    rag_search_tool, rag_index_tool = create_rag_tools_for_user(user_id)
    print(f"[Agent] ✅ RAG tools ready (user_id pre-bound)")
    
    # Get system instruction and metadata with allowed providers
    system_instruction = get_system_instruction(allowed_providers=allowed_providers)
    agent_description = get_agent_description()
    agent_name = get_agent_name()
    
    # Create ADK agent with MCP Toolset and user-bound RAG tools
    agent = Agent(
        name=agent_name,
        model=AGENT_MODEL,
        description=agent_description,
        instruction=system_instruction,
        tools=[mcp_toolset, rag_search_tool, rag_index_tool],
    )
    
    print(f"[Agent] ✅ Agent created: {agent_name} (Model: {AGENT_MODEL})")
    print(f"[Agent] Tools: Composio MCP, RAG Search, Document Indexer")
    
    # Cache the agent with the cache key
    _agent_cache[cache_key] = agent
    
    return agent


def clear_agent_cache(user_id: str | None = None) -> None:
    """
    Clear agent cache for a specific user or all users.
    
    Args:
        user_id: If provided, clears cache for that user only.
                 If None, clears cache for all users.
    """
    if user_id is None:
        _agent_cache.clear()
    elif user_id in _agent_cache:
        del _agent_cache[user_id]


# Default root_agent for ADK compatibility
# This is required for 'adk web' to work
# Uses a default user_id - in production, you might want to get this from config
DEFAULT_USER_ID = "default_09941"
root_agent = get_agent_for_user(DEFAULT_USER_ID)
