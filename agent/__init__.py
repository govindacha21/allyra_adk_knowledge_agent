"""
Allyra MCP Server package.

This package contains the agent, prompts, and tools configuration
following Google ADK best practices.
"""

from .agent import get_agent_for_user, clear_agent_cache, root_agent
from .prompts import get_system_instruction, get_agent_description, get_agent_name
from .composio_mcp import create_mcp_toolset, get_composio_client, get_available_toolkits

__all__ = [
    # Agent functions
    "get_agent_for_user",
    "clear_agent_cache",
    "root_agent",  # Required for ADK web compatibility
    # Prompt functions
    "get_system_instruction",
    "get_agent_description",
    "get_agent_name",
    # Tool functions
    "create_mcp_toolset",
    "get_composio_client",
    "get_available_toolkits",
]
