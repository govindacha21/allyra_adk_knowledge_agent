"""
Gemini File Search Tool Implementation.
This module bridges the Agent with the Gemini Knowledge Store.

The tool searches indexed documents first. If not found, it returns a structured
response that guides the agent to search cloud storage and potentially index new documents.
"""

import os
import logging
import tempfile
import time
import requests
from typing import Optional
from urllib.parse import urlparse, unquote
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
    ⚠️ MANDATORY FIRST TOOL - Always call this BEFORE searching cloud storage!
    
    Searches the Enterprise Knowledge Base using Gemini File Search.
    This tool searches through ALL indexed company documents, PDFs, policies, and reports.
    
    WHEN TO USE:
    - For ANY query about documents, files, or information that could be in a document
    - EVEN IF the user mentions a specific file name (e.g., "Knowledge Agent.pdf")
    - ALWAYS call this FIRST before using COMPOSIO or other cloud storage tools
    
    AFTER CALLING:
    - If found: Return the answer with citations
    - If NOT_FOUND: Then search cloud storage (Google Drive, OneDrive, SharePoint)
    
    Args:
        query: The search query or question to answer from the knowledge base
        user_id: The ID of the user making the request
        
    Returns:
        The answer found in the documents with citations, OR "NOT_FOUND" with instructions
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

    query_preview = query[:50] + "..." if len(query) > 50 else query
    print(f"[RAG] 🔍 search_knowledge_base called!")
    print(f"[RAG] Query: {query_preview}")
    print(f"[RAG] User: {user_id}")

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
        
        # Handle response - response.text may be None if there are non-text parts
        result = response.text
        
        # If text is None, try to extract text from parts manually
        if result is None:
            print("[RAG] ⚠️ response.text is None, extracting from parts...")
            result = ""
            if response.candidates and response.candidates[0].content and response.candidates[0].content.parts:
                for part in response.candidates[0].content.parts:
                    if hasattr(part, 'text') and part.text:
                        result += part.text
            
            # If still empty, check for grounding metadata or file search results
            if not result and response.candidates:
                candidate = response.candidates[0]
                if hasattr(candidate, 'grounding_metadata') and candidate.grounding_metadata:
                    print(f"[RAG] Grounding metadata found: {candidate.grounding_metadata}")
        
        # If still no result, treat as not found
        if not result or result.strip() == "":
            print("[RAG] ⚠️ No text content in response - treating as not found")
            return (
                f"NOT_FOUND_IN_KNOWLEDGE_BASE\n\n"
                f"The query '{query}' did not return any text response from the Knowledge Store.\n\n"
                f"MANDATORY NEXT STEP: You MUST now search the user's cloud storage for this document.\n"
                f"Call COMPOSIO_SEARCH_TOOLS with use_case: 'search for files in Google Drive' and query: '{query}'\n"
                f"Do NOT tell the user the document was not found until you have searched their cloud storage."
            )
        
        result_preview = result[:100] + "..." if len(result) > 100 else result
        print(f"[RAG] Response: {result_preview}")
        
        # Check if nothing was found
        if "NOT_FOUND" in result or "cannot find" in result.lower() or "could not find" in result.lower() or "no relevant" in result.lower():
            print("[RAG] ⚠️ Not found in Knowledge Store → Will search cloud storage")
            return (
                f"NOT_FOUND_IN_KNOWLEDGE_BASE\n\n"
                f"The query '{query}' did not match any indexed documents.\n\n"
                f"MANDATORY NEXT STEP: You MUST now search the user's cloud storage for this document.\n"
                f"Call COMPOSIO_SEARCH_TOOLS with use_case: 'search for files in Google Drive' and query: '{query}'\n"
                f"Do NOT tell the user the document was not found until you have searched their cloud storage."
            )
        
        print("[RAG] ✅ Found answer in Knowledge Store")
        return result

    except Exception as e:
        logger.error(f"[RAG] CRITICAL ERROR: {str(e)}", exc_info=True)
        return f"Tool Execution Failed: {str(e)}. You may try searching the user's cloud storage directly."


def _download_file_from_url(url: str, display_name: str) -> tuple[str, Optional[str]]:
    """
    Downloads a file from URL to a temporary location.
    
    Args:
        url: The URL to download from
        display_name: Display name for the file (used to determine extension)
        
    Returns:
        Tuple of (local_path, error_message). If error, local_path is empty.
    """
    try:
        print(f"[Index] 🔽 Downloading file from URL: {url[:80]}...")
        
        # Make request with timeout
        response = requests.get(url, timeout=120, stream=True)
        response.raise_for_status()
        
        # Determine file extension
        ext = ""
        if "." in display_name:
            ext = "." + display_name.rsplit(".", 1)[-1]
        elif "content-disposition" in response.headers:
            cd = response.headers["content-disposition"]
            if "filename=" in cd:
                filename = cd.split("filename=")[-1].strip('"\'')
                if "." in filename:
                    ext = "." + filename.rsplit(".", 1)[-1]
        
        # Default to .pdf if no extension found
        if not ext:
            content_type = response.headers.get("content-type", "")
            if "pdf" in content_type:
                ext = ".pdf"
            elif "word" in content_type or "document" in content_type:
                ext = ".docx"
            else:
                ext = ".pdf"  # Default assumption
        
        # Create temp file
        temp_dir = tempfile.mkdtemp(prefix="knowledge_agent_")
        safe_name = "".join(c if c.isalnum() or c in "._-" else "_" for c in display_name)
        if not safe_name.endswith(ext):
            safe_name += ext
        local_path = os.path.join(temp_dir, safe_name)
        
        # Write file
        with open(local_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        
        file_size = os.path.getsize(local_path)
        print(f"[Index] ✅ Downloaded to: {local_path} ({file_size} bytes)")
        return local_path, None
        
    except requests.exceptions.RequestException as e:
        error_msg = f"Failed to download file: {str(e)}"
        print(f"[Index] ❌ {error_msg}")
        return "", error_msg
    except Exception as e:
        error_msg = f"Unexpected error downloading file: {str(e)}"
        print(f"[Index] ❌ {error_msg}")
        return "", error_msg


def index_document_to_knowledge_base(
    file_path_or_url: str, 
    display_name: str,
    source: str = "manual",
    user_id: str = "system"
) -> str:
    """
    Indexes a document into the Gemini Knowledge Store for future searches.
    
    SUPPORTS BOTH:
    - URLs (https://...) - Will automatically download the file first
    - Local file paths - Will index directly
    
    Use this tool after finding a file in cloud storage that should be searchable.
    
    Args:
        file_path_or_url: URL to download from OR path to local file
        display_name: Human-readable name for the document (e.g., "Knowledge Agent.pdf")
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
    
    local_file_path = file_path_or_url
    temp_file_created = False
    
    # Handle URLs - download first
    if file_path_or_url.startswith("http://") or file_path_or_url.startswith("https://"):
        print(f"[Index] 🌐 URL detected, will download first: {file_path_or_url[:60]}...")
        local_file_path, error = _download_file_from_url(file_path_or_url, display_name)
        if error:
            return f"Error: {error}"
        temp_file_created = True
    
    # Handle remote sandbox paths - these are NOT accessible
    elif file_path_or_url.startswith("/home/user/") or file_path_or_url.startswith("/tmp/"):
        print(f"[Index] ⚠️ Remote sandbox path detected: {file_path_or_url}")
        return (
            f"Error: The path '{file_path_or_url}' is from a remote sandbox (Composio's server) and is not accessible. "
            f"Instead, please provide the DOWNLOAD URL for the file. "
            f"Use COMPOSIO tools to get the file's download URL (webViewLink or downloadUrl), then call this tool with that URL."
        )
    
    # Check local file exists
    if not os.path.exists(local_file_path):
        print(f"[Index] ⚠️ File not found: {local_file_path}")
        return f"Error: File not found at path: {local_file_path}"
    
    # Retry logic for transient 500 errors
    max_upload_retries = 3
    last_error = None
    
    for upload_attempt in range(max_upload_retries):
        try:
            print(f"[Index] 📥 Indexing document: {display_name} from {source}" + 
                  (f" (attempt {upload_attempt + 1}/{max_upload_retries})" if upload_attempt > 0 else ""))
            
            operation = client.file_search_stores.upload_to_file_search_store(
                file=local_file_path,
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
            
            # Wait for operation to complete
            print(f"[Index] ⏳ Waiting for indexing to complete...")
            retry_count = 0
            max_retries = 12  # Max 60 seconds
            while not operation.done and retry_count < max_retries:
                time.sleep(5)
                operation = client.operations.get(operation)
                retry_count += 1
                print(f"[Index] ... indexing in progress (attempt {retry_count}/{max_retries})")
            
            if not operation.done:
                print(f"[Index] ⚠️ Indexing is taking longer than expected, but it will continue in background")
            
            print(f"[Index] ✅ Successfully indexed: {display_name}")
            
            # Cleanup temp file
            if temp_file_created and os.path.exists(local_file_path):
                try:
                    os.remove(local_file_path)
                    os.rmdir(os.path.dirname(local_file_path))
                    print(f"[Index] 🗑️ Cleaned up temp file")
                except Exception:
                    pass  # Ignore cleanup errors
            
            return (
                f"Successfully indexed '{display_name}' into the Knowledge Base! "
                f"Now you should re-run search_knowledge_base with the original query to answer the user's question."
            )
            
        except Exception as e:
            last_error = e
            error_str = str(e)
            
            # Check if it's a retryable 500 error
            if "500" in error_str or "INTERNAL" in error_str:
                if upload_attempt < max_upload_retries - 1:
                    wait_time = (upload_attempt + 1) * 5  # 5, 10, 15 seconds
                    print(f"[Index] ⚠️ Server error (500), retrying in {wait_time}s...")
                    time.sleep(wait_time)
                    continue
            
            # Non-retryable error or max retries reached
            break
    
    # All retries failed
    logger.error(f"[RAG] Failed to index document after {max_upload_retries} attempts: {last_error}", exc_info=True)
    
    # Cleanup temp file on error
    if temp_file_created and os.path.exists(local_file_path):
        try:
            os.remove(local_file_path)
            os.rmdir(os.path.dirname(local_file_path))
        except Exception:
            pass
    
    return f"Failed to index document: {str(last_error)}. This may be a temporary server issue - you can try again later."


# Define the ADK Tools
gemini_rag_tool = FunctionTool(func=search_knowledge_base)
index_document_tool = FunctionTool(func=index_document_to_knowledge_base)