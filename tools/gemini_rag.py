"""
Gemini File Search Tool Implementation.
This module bridges the Agent with the Gemini Knowledge Store.

The tool searches indexed documents first. If not found, it returns a structured
response that guides the agent to search cloud storage and potentially index new documents.
"""

import os
import logging
import tempfile
from typing import Optional
from google import genai
from google.genai import types
from google.adk.tools import FunctionTool

# Initialize Logger
logger = logging.getLogger(__name__)

# Initialize Gemini Client (with fallback for missing key during import)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

# Get Store ID from environment
KNOWLEDGE_STORE_ID = os.environ.get("GEMINI_KNOWLEDGE_STORE_ID")


def search_knowledge_base(query: str, user_id: str) -> str:
    """
    Searches the Enterprise Knowledge Base using Gemini File Search.
    Use this tool to find information from company documents, PDFs, policies, and reports.
    
    IMPORTANT: If this tool returns "NOT_FOUND", you should:
    1. Search the user's connected cloud storage (Google Drive, OneDrive, SharePoint) for relevant documents
    2. If documents are found, inform the user and offer to analyze them directly
    
    Args:
        query: The search query or question to answer from the knowledge base
        user_id: The ID of the user making the request
        
    Returns:
        The answer found in the documents with citations, OR "NOT_FOUND" with guidance
    """
    global client
    
    # Reinitialize client if needed
    if client is None:
        api_key = os.environ.get("GEMINI_API_KEY", "")
        if api_key:
            client = genai.Client(api_key=api_key)
        else:
            return "System Error: GEMINI_API_KEY is not configured."
    
    if not KNOWLEDGE_STORE_ID:
        return (
            "System Error: GEMINI_KNOWLEDGE_STORE_ID is not configured. "
            "The Knowledge Store hasn't been set up yet. "
            "However, you can still search the user's connected cloud storage "
            "(Google Drive, OneDrive, SharePoint) for relevant documents using COMPOSIO_SEARCH_TOOLS."
        )

    logger.info(f"[RAG] 🔍 Searching Knowledge Store for user {user_id}: {query}")

    try:
        model_id = "gemini-2.5-flash"
        
        rag_prompt = f"""
        Question: {query}
        
        Instructions:
        1. Search the attached knowledge store thoroughly for the answer.
        2. If multiple versions of a document exist, prioritize the 'Final' or latest version.
        3. Cite the filename and relevant section for every fact you include.
        4. If you cannot find relevant information in the knowledge store, respond with exactly: 
           "NOT_FOUND: I could not find information about this topic in the indexed Knowledge Base."
        """

        response = client.models.generate_content(
            model=model_id,
            contents=rag_prompt,
            config=types.GenerateContentConfig(
                tools=[
                    types.Tool(
                        file_search=types.FileSearch(
                            file_search_store_names=[KNOWLEDGE_STORE_ID]
                        )
                    )
                ]
            )
        )
        
        result = response.text
        logger.info(f"[RAG] Response received: {result[:200]}...")
        
        # Check if nothing was found
        if "NOT_FOUND" in result or "cannot find" in result.lower() or "could not find" in result.lower() or "no relevant" in result.lower():
            logger.info("[RAG] No results in Knowledge Store. Agent should search cloud storage.")
            return (
                f"NOT_FOUND_IN_KNOWLEDGE_BASE\n\n"
                f"The query '{query}' did not match any indexed documents.\n\n"
                f"MANDATORY NEXT STEP: You MUST now search the user's cloud storage for this document.\n"
                f"Call COMPOSIO_SEARCH_TOOLS with use_case: 'search for files in Google Drive' and query: '{query}'\n"
                f"Do NOT tell the user the document was not found until you have searched their cloud storage."
            )
        
        logger.info("[RAG] ✅ Found answer in Knowledge Store")
        return result

    except Exception as e:
        logger.error(f"[RAG] CRITICAL ERROR: {str(e)}", exc_info=True)
        return f"Tool Execution Failed: {str(e)}. You may try searching the user's cloud storage directly."


def index_document_to_knowledge_base(
    file_path: str, 
    display_name: str,
    source: str = "manual",
    user_id: str = "system"
) -> str:
    """
    Indexes a document into the Gemini Knowledge Store for future searches.
    Use this tool after downloading a file from cloud storage that should be searchable.
    
    Args:
        file_path: Path to the local file to index (must be downloaded first)
        display_name: Human-readable name for the document
        source: Where the document came from (e.g., "google_drive", "onedrive", "sharepoint")
        user_id: The ID of the user who requested the indexing
        
    Returns:
        Success or error message
    """
    global client
    
    if client is None:
        api_key = os.environ.get("GEMINI_API_KEY", "")
        if api_key:
            client = genai.Client(api_key=api_key)
        else:
            return "Error: GEMINI_API_KEY is not configured."
    
    if not KNOWLEDGE_STORE_ID:
        return "Error: GEMINI_KNOWLEDGE_STORE_ID is not configured. Cannot index documents."
    
    if not os.path.exists(file_path):
        return f"Error: File not found at path: {file_path}"
    
    try:
        logger.info(f"[RAG] 📥 Indexing document: {display_name} from {source}")
        
        client.file_search_stores.upload_to_file_search_store(
            file=file_path,
            file_search_store_name=KNOWLEDGE_STORE_ID,
            config={
                'display_name': display_name,
                'custom_metadata': [
                    {'key': 'source', 'string_value': source},
                    {'key': 'indexed_by', 'string_value': user_id},
                    {'key': 'auto_indexed', 'string_value': 'true'}
                ]
            }
        )
        
        logger.info(f"[RAG] ✅ Successfully indexed: {display_name}")
        return f"Successfully indexed '{display_name}' into the Knowledge Base. It will be searchable in future queries."
        
    except Exception as e:
        logger.error(f"[RAG] Failed to index document: {e}", exc_info=True)
        return f"Failed to index document: {str(e)}"


# Define the ADK Tools
gemini_rag_tool = FunctionTool(func=search_knowledge_base)
index_document_tool = FunctionTool(func=index_document_to_knowledge_base)