"""
Gemini File Search Tool Implementation.
This module bridges the Agent with the Gemini Knowledge Store.

Each user has their own Knowledge Store (user-specific, not shared).
Stores are created on-demand when a user first indexes a document.

IMPORTANT: Tools use ToolContext to automatically receive user_id from the ADK runtime.
This prevents the LLM from asking users for their user_id.
"""

import os
import logging
import tempfile
import time
import requests
from typing import Optional, Dict
from urllib.parse import urlparse, unquote
from google import genai
from google.genai import types
from google.adk.tools import FunctionTool, ToolContext

# Initialize Logger
logger = logging.getLogger(__name__)

# Initialize Gemini Client (with fallback for missing key during import)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

# Cache for user_id -> knowledge_store_id mapping
# This avoids repeated API calls to list/create stores
_user_store_cache: Dict[str, str] = {}

# Store name prefix for user-specific stores
STORE_NAME_PREFIX = "user_knowledge_store_"


def _get_or_create_user_store(user_id: str) -> tuple[str, Optional[str]]:
    """
    Gets or creates a Knowledge Store for a specific user.
    
    Each user has their own isolated Knowledge Store.
    Store names follow the pattern: user_knowledge_store_{user_id}
    
    Args:
        user_id: The unique identifier for the user
        
    Returns:
        Tuple of (store_id, error_message). If error, store_id is empty.
    """
    global client, _user_store_cache
    
    # Check cache first
    if user_id in _user_store_cache:
        store_id = _user_store_cache[user_id]
        print(f"[RAG] 📦 Using cached store for user {user_id}: {store_id}")
        return store_id, None
    
    # Reinitialize client if needed
    if client is None:
        api_key = os.environ.get("GEMINI_API_KEY", "")
        if api_key:
            client = genai.Client(api_key=api_key)
        else:
            return "", "GEMINI_API_KEY is not configured"
    
    # Create a safe store display name from user_id
    safe_user_id = "".join(c if c.isalnum() or c in "_-" else "_" for c in user_id)
    store_display_name = f"{STORE_NAME_PREFIX}{safe_user_id}"
    
    print(f"[RAG] 🔍 Looking for Knowledge Store for user: {user_id}")
    
    try:
        # List existing stores to find user's store
        stores = client.file_search_stores.list()
        
        for store in stores:
            if store.display_name == store_display_name:
                store_id = store.name
                _user_store_cache[user_id] = store_id
                print(f"[RAG] ✅ Found existing store for user {user_id}: {store_id}")
                return store_id, None
        
        # Store doesn't exist - create it
        print(f"[RAG] 📝 Creating new Knowledge Store for user: {user_id}")
        
        new_store = client.file_search_stores.create(
            config=types.CreateFileSearchStoreConfig(
                display_name=store_display_name
            )
        )
        
        store_id = new_store.name
        _user_store_cache[user_id] = store_id
        print(f"[RAG] ✅ Created new store for user {user_id}: {store_id}")
        return store_id, None
        
    except Exception as e:
        error_msg = f"Failed to get/create Knowledge Store: {str(e)}"
        logger.error(f"[RAG] {error_msg}", exc_info=True)
        return "", error_msg


def search_knowledge_base(query: str, tool_context: ToolContext = None, user_id: str = None) -> str:
    """
    ⚠️ MANDATORY FIRST TOOL - Always call this BEFORE searching cloud storage!
    
    Searches the user's personal Knowledge Base using Gemini File Search.
    Each user has their own isolated Knowledge Store containing their indexed documents.
    
    WHEN TO USE:
    - For ANY query about documents, files, or information that could be in a document
    - EVEN IF the user mentions a specific file name (e.g., "InfoFinder.pdf")
    - ALWAYS call this FIRST before using COMPOSIO or other cloud storage tools
    
    AFTER CALLING:
    - If found: Return the answer with citations
    - If NOT_FOUND: Then search cloud storage (Google Drive, OneDrive, SharePoint)
    
    Args:
        query: The search query or question to answer from the knowledge base
        tool_context: ADK ToolContext (automatically injected, contains user_id)
        user_id: Optional user_id if called directly (without ToolContext)
        
    Returns:
        The answer found in the documents with citations, OR "NOT_FOUND" with instructions
    """
    global client
    
    # Extract user_id from ToolContext if not provided directly
    if user_id is None:
        if tool_context is None:
            return "System Error: user_id is required but not provided."
        user_id = tool_context.user_id
    
    # Reinitialize client if needed
    if client is None:
        api_key = os.environ.get("GEMINI_API_KEY", "")
        if api_key:
            client = genai.Client(api_key=api_key)
        else:
            return "System Error: GEMINI_API_KEY is not configured."
    
    query_preview = query[:50] + "..." if len(query) > 50 else query
    print(f"[RAG] 🔍 search_knowledge_base called!")
    print(f"[RAG] Query: {query_preview}")
    print(f"[RAG] User: {user_id}")
    
    # Get or create user's Knowledge Store
    store_id, error = _get_or_create_user_store(user_id)
    
    if error:
        print(f"[RAG] ⚠️ Could not access user's Knowledge Store: {error}")
        return (
            f"System Error: Could not access your Knowledge Store. {error}\n\n"
            f"However, you can still search the user's connected cloud storage "
            f"(Google Drive, OneDrive, SharePoint) for relevant documents using COMPOSIO_SEARCH_TOOLS."
        )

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
                            file_search_store_names=[store_id]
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
                f"The query '{query}' did not return any text response from your Knowledge Store.\n\n"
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
                f"The query '{query}' did not match any indexed documents in your personal Knowledge Store.\n\n"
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
        temp_dir = tempfile.mkdtemp(prefix="infofinder_")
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
        
        # ⚠️ Validate: Check if we got HTML instead of actual file content
        # This happens when using Google Drive view URLs or when auth is required
        content_type = response.headers.get("content-type", "").lower()
        if "text/html" in content_type:
            print(f"[Index] ❌ Downloaded HTML instead of file! Content-Type: {content_type}")
            # Clean up the invalid file
            try:
                os.remove(local_path)
                os.rmdir(os.path.dirname(local_path))
            except Exception:
                pass
            return "", (
                "Downloaded HTML page instead of file content. "
                "This usually means the URL is a view link, not a download link. "
                "For Google Drive, use webContentLink or GOOGLEDRIVE_DOWNLOAD_FILE action."
            )
        
        # Also check file magic bytes for PDF files
        if ext.lower() == ".pdf":
            with open(local_path, "rb") as f:
                magic_bytes = f.read(5)
            if magic_bytes != b'%PDF-':
                print(f"[Index] ❌ File doesn't have PDF magic bytes! Got: {magic_bytes[:20]}")
                # Check if it's HTML
                with open(local_path, "rb") as f:
                    first_bytes = f.read(100)
                if b'<!DOCTYPE' in first_bytes or b'<html' in first_bytes.lower():
                    try:
                        os.remove(local_path)
                        os.rmdir(os.path.dirname(local_path))
                    except Exception:
                        pass
                    return "", (
                        "Downloaded HTML page instead of PDF. "
                        "The URL returned a web page, not the actual file. "
                        "For Google Drive, request the 'webContentLink' field or use GOOGLEDRIVE_DOWNLOAD_FILE."
                    )
        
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
    tool_context: ToolContext = None,
    source: str = "manual",
    user_id: str = None
) -> str:
    """
    Indexes a document into the user's personal Knowledge Store for future searches.
    
    Each user has their own isolated Knowledge Store. Documents indexed by one user
    are NOT visible to other users.
    
    SUPPORTS BOTH:
    - URLs (https://...) - Will automatically download the file first
    - Local file paths - Will index directly
    
    Use this tool after finding a file in cloud storage that should be searchable.
    
    Args:
        file_path_or_url: URL to download from OR path to local file
        display_name: Human-readable name for the document (e.g., "InfoFinder.pdf")
        tool_context: ADK ToolContext (automatically injected, contains user_id)
        source: Where the document came from (e.g., "google_drive", "onedrive", "sharepoint")
        user_id: Optional user_id if called directly (without ToolContext)
        
    Returns:
        Success or error message
    """
    global client
    
    # Extract user_id from ToolContext if not provided directly
    if user_id is None:
        if tool_context is None:
            return "Error: user_id is required but not provided."
        user_id = tool_context.user_id
    
    if client is None:
        api_key = os.environ.get("GEMINI_API_KEY", "")
        if api_key:
            client = genai.Client(api_key=api_key)
        else:
            return "Error: GEMINI_API_KEY is not configured."
    
    # Get or create user's Knowledge Store
    store_id, error = _get_or_create_user_store(user_id)
    
    if error:
        return f"Error: Could not access your Knowledge Store. {error}"
    
    local_file_path = file_path_or_url
    temp_file_created = False
    
    # Handle URLs - download first
    if file_path_or_url.startswith("http://") or file_path_or_url.startswith("https://"):
        download_url = file_path_or_url
        
        # ⚠️ CRITICAL: Convert Google Drive view URLs to download URLs
        # View URLs return HTML pages, not the actual file content!
        if "drive.google.com" in file_path_or_url and "/view" in file_path_or_url:
            # Extract file ID from view URL and convert to download URL
            # Format: https://drive.google.com/file/d/{FILE_ID}/view?...
            import re
            match = re.search(r'/file/d/([a-zA-Z0-9_-]+)', file_path_or_url)
            if match:
                file_id = match.group(1)
                # Use the direct download URL format
                download_url = f"https://drive.google.com/uc?export=download&id={file_id}"
                print(f"[Index] ⚠️ Converted Google Drive view URL to download URL")
                print(f"[Index]    View URL: {file_path_or_url[:60]}...")
                print(f"[Index]    Download URL: {download_url}")
            else:
                print(f"[Index] ⚠️ WARNING: Google Drive view URL detected but couldn't extract file ID!")
                return (
                    f"Error: The provided URL is a Google Drive VIEW link, not a download link. "
                    f"View links return HTML pages, not the actual file. "
                    f"Please use GOOGLEDRIVE_GET_FILE_CONTENT or request 'webContentLink' field to get the download URL."
                )
        
        # ⚠️ CRITICAL: Detect SharePoint/OneDrive webUrl (view links that require auth)
        # These URLs look like: https://*.sharepoint.com/personal/*/Documents/*
        # They require OAuth authentication and will return 403 FORBIDDEN
        elif "sharepoint.com" in file_path_or_url or "1drv.ms" in file_path_or_url:
            # Check if this looks like a webUrl (view link) vs a download URL
            # Download URLs from @microsoft.graph.downloadUrl contain temporary auth tokens
            # and typically look like: https://*.sharepoint.com/_layouts/15/download.aspx?...
            # or contain blob storage URLs with SAS tokens
            is_likely_download_url = (
                "download.aspx" in file_path_or_url or
                "blob.core.windows.net" in file_path_or_url or
                "_layouts/15/download" in file_path_or_url or
                "tempauth" in file_path_or_url.lower() or
                "sp=r" in file_path_or_url  # SAS token signature
            )
            
            if not is_likely_download_url:
                print(f"[Index] ❌ SharePoint/OneDrive webUrl detected (requires authentication): {file_path_or_url[:80]}...")
                return (
                    f"Error: The provided URL is a SharePoint/OneDrive VIEW link (webUrl), not a download link. "
                    f"View links require authentication and will return 403 FORBIDDEN. "
                    f"Please use the '@microsoft.graph.downloadUrl' field instead. "
                    f"When calling ONE_DRIVE_SEARCH_ITEMS or ONE_DRIVE_GET_DRIVE_ITEM, include '@microsoft.graph.downloadUrl' in the select parameter. "
                    f"Example: select='id,name,@microsoft.graph.downloadUrl'"
                )
            else:
                print(f"[Index] ✅ SharePoint/OneDrive download URL detected")
        
        print(f"[Index] 🌐 URL detected, will download first: {download_url[:60]}...")
        local_file_path, error = _download_file_from_url(download_url, display_name)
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
    
    # Validate file extension - supported formats for Gemini File Search
    SUPPORTED_EXTENSIONS = {
        '.pdf', '.docx', '.doc', '.txt', '.md', '.html', '.htm',
        '.xlsx', '.xls', '.csv', '.tsv', '.pptx',
        '.py', '.js', '.java', '.cpp', '.c', '.h', '.json', '.xml'
    }
    file_ext = os.path.splitext(local_file_path)[1].lower()
    if file_ext not in SUPPORTED_EXTENSIONS:
        print(f"[Index] ⚠️ Unsupported file format: {file_ext}")
        return f"Error: File format '{file_ext}' is not supported for indexing. Supported formats: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
    
    # Check file size (max 100MB for Gemini File Search)
    file_size = os.path.getsize(local_file_path)
    MAX_FILE_SIZE = 100 * 1024 * 1024  # 100MB
    if file_size > MAX_FILE_SIZE:
        print(f"[Index] ⚠️ File too large: {file_size} bytes (max {MAX_FILE_SIZE})")
        return f"Error: File is too large ({file_size / 1024 / 1024:.1f}MB). Maximum supported size is 100MB."
    
    # Log store ID for debugging
    print(f"[Index] 📦 User's Knowledge Store: {store_id}")
    print(f"[Index] 👤 User: {user_id}")
    
    # Retry logic for transient 500 errors
    max_upload_retries = 3
    last_error = None
    
    for upload_attempt in range(max_upload_retries):
        try:
            print(f"[Index] 📥 Indexing document: {display_name} from {source}" + 
                  (f" (attempt {upload_attempt + 1}/{max_upload_retries})" if upload_attempt > 0 else ""))
            
            operation = client.file_search_stores.upload_to_file_search_store(
                file=local_file_path,
                file_search_store_name=store_id,
                config={
                    'display_name': display_name,
                    'custom_metadata': [
                        {'key': 'source', 'string_value': source},
                        {'key': 'indexed_by', 'string_value': user_id},
                        {'key': 'user_id', 'string_value': user_id},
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
            
            print(f"[Index] ✅ Successfully indexed: {display_name} for user {user_id}")
            
            # Cleanup temp file
            if temp_file_created and os.path.exists(local_file_path):
                try:
                    os.remove(local_file_path)
                    os.rmdir(os.path.dirname(local_file_path))
                    print(f"[Index] 🗑️ Cleaned up temp file")
                except Exception:
                    pass  # Ignore cleanup errors
            
            return (
                f"Successfully indexed '{display_name}' into your personal Knowledge Base! "
                f"Now you should re-run search_knowledge_base with the original query to answer the user's question."
            )
            
        except Exception as e:
            last_error = e
            error_str = str(e)
            
            # Log detailed error information
            print(f"[Index] ❌ Error during upload: {error_str}")
            
            # Check for specific error types
            if "404" in error_str or "NOT_FOUND" in error_str:
                print(f"[Index] ❌ Knowledge Store not found! Store ID: {store_id}")
                # Clear cache and retry with fresh store
                if user_id in _user_store_cache:
                    del _user_store_cache[user_id]
                break  # Don't retry - store doesn't exist
            
            if "403" in error_str or "PERMISSION_DENIED" in error_str:
                print(f"[Index] ❌ Permission denied! API key may not have file search permissions.")
                break  # Don't retry - permission issue
            
            if "400" in error_str or "INVALID" in error_str:
                print(f"[Index] ❌ Invalid request - file format may not be supported or file is corrupted.")
                break  # Don't retry - bad request
            
            # Check if it's a retryable 500 error
            if "500" in error_str or "INTERNAL" in error_str:
                if upload_attempt < max_upload_retries - 1:
                    wait_time = (upload_attempt + 1) * 5  # 5, 10, 15 seconds
                    print(f"[Index] ⚠️ Server error (500), retrying in {wait_time}s...")
                    time.sleep(wait_time)
                    continue
                else:
                    print(f"[Index] ❌ 500 error persists. Possible causes:")
                    print(f"         - Knowledge Store ID may be invalid: {store_id}")
                    print(f"         - File format (.doc) may have parsing issues")
                    print(f"         - Gemini File Search service may be down")
            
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
    
    # Provide specific guidance based on error type
    error_str = str(last_error)
    if "500" in error_str or "INTERNAL" in error_str:
        return (
            f"Failed to index document due to a server error (500 INTERNAL). "
            f"Possible causes:\n"
            f"1. The Knowledge Store may not exist or the ID is invalid\n"
            f"2. The file format (.doc) may have parsing issues - try converting to .docx or .pdf\n"
            f"3. The Gemini File Search service may be temporarily unavailable\n\n"
            f"You can still help the user by reading the document directly using Composio tools."
        )
    elif "404" in error_str or "NOT_FOUND" in error_str:
        return (
            f"Failed to index document: Knowledge Store not found. "
            f"There was an issue accessing your personal Knowledge Store. "
            f"Please try again or contact support."
        )
    elif "403" in error_str or "PERMISSION" in error_str:
        return (
            f"Failed to index document: Permission denied. "
            f"The API key does not have permission to upload to the Knowledge Store."
        )
    else:
        return f"Failed to index document: {str(last_error)}. This may be a temporary server issue - you can try again later."


def clear_user_store_cache(user_id: str = None):
    """
    Clears the Knowledge Store cache for a user or all users.
    
    Args:
        user_id: Specific user to clear cache for, or None to clear all
    """
    global _user_store_cache
    
    if user_id:
        if user_id in _user_store_cache:
            del _user_store_cache[user_id]
            print(f"[RAG] 🗑️ Cleared store cache for user: {user_id}")
    else:
        _user_store_cache.clear()
        print("[RAG] 🗑️ Cleared all store caches")


def create_rag_tools_for_user(user_id: str) -> tuple:
    """
    Creates user-specific RAG tools with user_id pre-bound.
    
    Uses wrapper functions (not functools.partial) for Python 3.11 compatibility.
    The LLM only sees the remaining parameters (query, file_path, etc.) and will
    NOT ask the user for their user_id.
    
    Args:
        user_id: The user ID to bind to the tools
        
    Returns:
        Tuple of (search_tool, index_tool) with user_id pre-bound
    """
    
    # Create wrapper function for search_knowledge_base
    # Using a proper function (not partial) for Python 3.11 compatibility
    def user_search_knowledge_base(query: str) -> str:
        """
        Searches the Knowledge Base using Gemini File Search.
        Contains indexed documents from the user's cloud storage.
        
        WHEN TO USE:
        - For ANY query about documents, files, or information that could be in a document
        - EVEN IF the user mentions a specific file name
        - ALWAYS call this FIRST before using COMPOSIO or other cloud storage tools
        
        AFTER CALLING:
        - If found: Return the answer with citations
        - If NOT_FOUND: Then search cloud storage (Google Drive, OneDrive, SharePoint)
        
        Args:
            query: The search query or question to answer from the knowledge base
            
        Returns:
            The answer found in the documents with citations, OR "NOT_FOUND" with instructions
        """
        return search_knowledge_base(query=query, user_id=user_id)
    
    # Set function name for ADK
    user_search_knowledge_base.__name__ = "search_knowledge_base"
    
    # Create wrapper function for index_document_to_knowledge_base
    def user_index_document(file_path_or_url: str, display_name: str, source: str = "manual") -> str:
        """
        Indexes a document into the Knowledge Store for future searches.
        
        SUPPORTS BOTH:
        - URLs (https://...) - Will automatically download the file first
        - Local file paths - Will index directly
        
        Use this tool after finding a file in cloud storage that should be searchable.
        
        Args:
            file_path_or_url: URL to download from OR path to local file
            display_name: Human-readable name for the document (e.g., "Report.pdf")
            source: Where the document came from (e.g., "google_drive", "onedrive", "sharepoint")
            
        Returns:
            Success or error message
        """
        return index_document_to_knowledge_base(
            file_path_or_url=file_path_or_url,
            display_name=display_name,
            source=source,
            user_id=user_id
        )
    
    # Set function name for ADK
    user_index_document.__name__ = "index_document_to_knowledge_base"
    
    # Create FunctionTools with the wrapper functions
    search_tool = FunctionTool(func=user_search_knowledge_base)
    index_tool = FunctionTool(func=user_index_document)
    
    print(f"[RAG] 🔧 Created user-bound RAG tools for user: {user_id}")
    
    return search_tool, index_tool


# Legacy module-level tools for backward compatibility (e.g., adk web)
# These use a default user_id and should only be used for testing
gemini_rag_tool = FunctionTool(func=search_knowledge_base)
index_document_tool = FunctionTool(func=index_document_to_knowledge_base)
