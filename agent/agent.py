"""
Agent creation and management.

Following Google ADK best practices, this module handles agent instantiation
using separated prompts and tools configuration.
"""

from google.adk.agents import Agent
from .composio_mcp import create_mcp_toolset
from .prompts import get_system_instruction, get_agent_description, get_agent_name


from tools.gemini_rag import gemini_rag_tool, index_document_tool

# Cache for agents per user_id
_agent_cache: dict[str, Agent] = {}

# Agent model configuration
AGENT_MODEL = "gemini-2.5-flash"


def get_agent_for_user(user_id: str) -> Agent:
    """
    Get or create an agent for a specific user_id.
    
    Agents are cached per user_id to avoid recreating them. Each user gets
    their own agent instance with isolated tool sessions.
    
    Args:
        user_id: The user ID to create/get agent for
        
    Returns:
        Agent: Configured Google ADK Agent for the specified user_id
    """
    # Return cached agent if exists
    if user_id in _agent_cache:
        print(f"[Agent] Using cached agent for user: {user_id}")
        return _agent_cache[user_id]
    
    print(f"[Agent] Creating new agent for user: {user_id}")
    
    # Create MCP toolset for this user
    print(f"[Agent] Initializing Composio MCP Toolset...")
    mcp_toolset = create_mcp_toolset(user_id=user_id)
    print(f"[Agent] ✅ MCP Toolset ready (Google Drive, OneDrive, SharePoint)")
    
    # Get system instruction and metadata
    system_instruction = get_system_instruction()
    agent_description = get_agent_description()
    agent_name = get_agent_name()
    
    # Create ADK agent with MCP Toolset
    agent = Agent(
        name=agent_name,
        model=AGENT_MODEL,
        description=agent_description,
        instruction=system_instruction,
        tools=[mcp_toolset, gemini_rag_tool, index_document_tool],
    )
    
    print(f"[Agent] ✅ Agent created: {agent_name} (Model: {AGENT_MODEL})")
    print(f"[Agent] Tools: Composio MCP, RAG Search, Document Indexer")
    
    # Cache the agent
    _agent_cache[user_id] = agent
    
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
