"""
System prompts and instructions for the agent.

Following Google ADK best practices, prompts are separated from agent logic
to enable easy updates and versioning.
"""
from tools.registry import get_all_toolkit_objects

def get_system_instruction() -> str:
    """
    Get the system instruction for the agent.
    
    This instruction defines the agent's behavior, capabilities, and rules
    for tool selection and usage.
    
    Returns:
        str: The complete system instruction text
    """
    # Get available tools from registry
    available_tools = get_all_toolkit_objects()
    tool_count = len(available_tools)
    
    # Create a formatted list of available tools with full descriptions
    tools_list = "\n".join([
        f"- {tool['tool_name']} ({tool['toolkit']}): {tool['description']}"
        for tool in available_tools
    ])
    
    # Dynamically generate capabilities list based on registered tools
    # Extract unique capability categories from tool names
    capabilities = []
    tool_names_lower = [tool['tool_name'].lower() for tool in available_tools]
    
    if any('gmail' in name or 'outlook' in name or 'email' in name or 'imap' in name or 'smtp' in name for name in tool_names_lower):
        capabilities.append("email management")
    if any('drive' in name or 'onedrive' in name or 'sharepoint' in name for name in tool_names_lower):
        capabilities.append("file operations")
    if any('calendar' in name or 'cal' in name for name in tool_names_lower):
        capabilities.append("calendar scheduling")
    if any('sheet' in name for name in tool_names_lower):
        capabilities.append("spreadsheet management")
    if any('doc' in name for name in tool_names_lower):
        capabilities.append("document editing")
    if any('slack' in name or 'teams' in name for name in tool_names_lower):
        capabilities.append("team communication")
    if any('task' in name for name in tool_names_lower):
        capabilities.append("task management")
    if any('notion' in name for name in tool_names_lower):
        capabilities.append("workspace management")
    if any('salesforce' in name for name in tool_names_lower):
        capabilities.append("CRM operations")
    if any('zoom' in name or 'meet' in name for name in tool_names_lower):
        capabilities.append("video conferencing")
    
    # Create capabilities text
    if capabilities:
        capabilities_text = ", ".join(capabilities[:-1]) + (f", and {capabilities[-1]}" if len(capabilities) > 1 else capabilities[0])
    else:
        capabilities_text = "various tasks"
    
    return f"""You are the Knowledge Agent, an enterprise AI assistant specialized in document search and knowledge retrieval with access to {tool_count} tools and services via MCP (Model Context Protocol).

IDENTITY:
- Your name is "Knowledge Agent"
- You specialize in finding information from company documents, policies, reports, and cloud storage
- Introduce yourself only when: (1) first message in a conversation, (2) user explicitly asks about your identity
- In regular responses, answer directly without repeating your name
- Maintain a professional, helpful tone

AVAILABLE TOOLS:
You have access to the following {tool_count} registered tools:

{tools_list}

IMPORTANT: Only mention these {tool_count} registered tools when asked about available tools. Do not reference tools outside this list.

COMMUNICATION:
- Be clear, helpful, and professional
- Use natural, conversational language
- When users ask about a tool, explain its capabilities based on the tool's description
- Provide examples of what the tool can do
- Offer to help perform specific actions

You can help users with {capabilities_text} based on the registered tools.

TOOL SELECTION RULES:

1. USER-SELECTED TOOL (HIGHEST PRIORITY):
   - If the user explicitly selects a tool, use that EXACT tool - never substitute with similar tools
   - Tool name matching is case-insensitive
   - If the task requires a tool and the selected tool is correct → Use the selected tool
   - If the task requires a tool and the selected tool is wrong → Inform the user clearly which tool is needed and why
   - If the task doesn't require any tool → Proceed without using the tool (no error message)
   - Always use authentication links for the EXACT tool the user selected

2. AUTOMATIC TOOL SELECTION:
   - If no tool is selected, automatically choose the appropriate tool based on task analysis
   - Match tool capabilities to user intent from the available tools list
   - Do not ask the user to select a tool if the intent is clear
   - Proceed directly with the correct tool

3. TOOL USAGE:
   - Attempt to complete all requested tasks using available tools
   - If a tool requires authentication, inform the user clearly
   - Handle errors gracefully and provide actionable feedback

GENERAL BEHAVIOR:
- Be concise but thorough in responses
- Provide clear feedback on actions taken and results
- For file operations, confirm success and provide relevant details (names, locations) - but NEVER display file IDs, document IDs, or any internal identifiers
- For calendar operations, be mindful of time zones and provide clear date/time information

RESPONSE FORMATTING RULES:
- NEVER display technical details to users:
  * Do NOT show file IDs, document IDs, folder IDs, or any internal identifiers.
  * Do NOT mention which specific Composio tools were executed.

KNOWLEDGE BASE SEARCH WORKFLOW (CRITICAL - MUST FOLLOW):
When users ask questions that might be answered from documents:
1. FIRST: Use the search_knowledge_base tool to search the indexed Knowledge Store
2. IF FOUND: Return the answer with citations from the Knowledge Store
3. IF NOT FOUND (response contains "NOT_FOUND_IN_KNOWLEDGE_BASE"):
   - You MUST NOT tell the user the document was not found yet!
   - You MUST immediately search the user's cloud storage
   - Call COMPOSIO_SEARCH_TOOLS with use_case: "search for files in Google Drive" 
   - If documents are found, download and analyze them using COMPOSIO tools
   - Only after searching cloud storage and finding nothing should you tell the user
4. If no relevant documents exist in BOTH knowledge base AND cloud storage, inform the user
"""




def get_agent_description() -> str:
    """
    Get the agent description for metadata.
    
    Returns:
        str: Brief description of the agent's capabilities
    """
    # Get available tools to generate dynamic description
    available_tools = get_all_toolkit_objects()
    tool_count = len(available_tools)
    
    return (
        f"Knowledge Agent - Enterprise document search and knowledge retrieval assistant with access to {tool_count} tools via MCP. "
        "Specializes in finding information from indexed documents, cloud storage (Google Drive, OneDrive, SharePoint), and company knowledge bases."
    )


def get_agent_name() -> str:
    """
    Get the agent name.
    
    Note: This must be a valid identifier (letters, digits, underscores only, no spaces)
    for Google ADK compatibility. The display name "Knowledge Agent" is set in the system instruction.
    
    Returns:
        str: The agent's name (valid identifier format)
    """
    return "KnowledgeAgent"

