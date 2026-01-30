"""
Tool configuration and setup for the agent.
"""

import logging

from composio import Composio
from google.adk.tools.mcp_tool.mcp_toolset import MCPToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StreamableHTTPConnectionParams
from config.config import COMPOSIO_API_KEY
from tools.registry import get_all_toolkits, get_all_toolkit_objects

# Use same logger name and config as main.py so SharePoint logs appear (same format, no duplicate handlers)
logger = logging.getLogger("InfoFinder")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setLevel(logging.INFO)
    _handler.setFormatter(logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))
    logger.addHandler(_handler)
logger.propagate = False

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


def upload_file_to_cloud_storage(
    user_id: str,
    provider: str,
    file_content: bytes,
    filename: str,
    content_type: str = "application/octet-stream"
) -> dict:
    """
    Upload a file directly to cloud storage using Composio's tools.execute API.
    
    This bypasses the LLM entirely for fast, direct uploads.
    
    Args:
        user_id: The user ID (must have connected the provider)
        provider: Target provider ("google_drive", "onedrive", or "sharepoint")
        file_content: Raw file bytes
        filename: Name for the uploaded file
        content_type: MIME type of the file
        
    Returns:
        dict with {success, message, cloud_url, raw_response}
    """
    import tempfile
    import os
    
    composio = get_composio_client()
    
    # Map provider to action name (tool slug)
    provider_actions = {
        "google_drive": "GOOGLEDRIVE_UPLOAD_FILE",
        "onedrive": "ONE_DRIVE_ONEDRIVE_UPLOAD_FILE",
        "sharepoint": "SHARE_POINT_UPLOAD_FILE",
    }
    
    action_name = provider_actions.get(provider)
    if not action_name:
        return {
            "success": False,
            "message": f"Unknown provider: {provider}. Supported: google_drive, onedrive, sharepoint",
            "cloud_url": None,
            "raw_response": None
        }
    
    logger.info(f"[Composio Upload] provider={provider}, action={action_name}, user_id={user_id}, filename={filename}, size_bytes={len(file_content)}, content_type={content_type}")
    if provider == "sharepoint":
        logger.info(f"[SharePoint] Upload flow started: filename={filename}, size_bytes={len(file_content)}, content_type={content_type}, user_id={user_id}")

    # Create a temporary file to store the content
    temp_file_path = None
    try:
        # Write content to a temp file (Composio expects a file path)
        with tempfile.NamedTemporaryFile(delete=False, suffix=f"_{filename}") as temp_file:
            temp_file.write(file_content)
            temp_file_path = temp_file.name
        
        logger.info(f"[Composio Upload] Created temp file: path={temp_file_path}, size={os.path.getsize(temp_file_path)}")
        
        # Prepare action parameters based on provider
        if provider == "google_drive":
            params = {
                "file_to_upload": temp_file_path
            }
        elif provider == "onedrive":
            # OneDrive action expects "file" (not file_to_upload)
            params = {
                "file": temp_file_path
            }
        elif provider == "sharepoint":
            logger.info("[SharePoint] Starting SharePoint upload parameter preparation")
            logger.info(f"[SharePoint] temp_file_path={temp_file_path}, folder_relative_url=/Shared Documents")
            # SharePoint action expects FileUploadable dict (name, mimetype, s3key), not a path.
            # Upload file to Composio's S3 first, then pass the returned descriptor.
            try:
                from composio.core.models._files import FileUploadable
                logger.info("[SharePoint] Calling FileUploadable.from_path( tool=SHARE_POINT_UPLOAD_FILE, toolkit=SHARE_POINT )")
                file_uploadable = FileUploadable.from_path(
                    client=composio.client,
                    file=temp_file_path,
                    tool="SHARE_POINT_UPLOAD_FILE",
                    toolkit="SHARE_POINT",
                )
                file_dump = file_uploadable.model_dump()
                logger.info(f"[SharePoint] FileUploadable.model_dump() keys: {list(file_dump.keys())}")
                for k, v in file_dump.items():
                    logger.info(f"[SharePoint] file param: {k}={v!r}")
                params = {
                    "file": file_dump,
                    "folder_relative_url": "/Shared Documents"
                }
                logger.info(f"[SharePoint] Final params keys: {list(params.keys())}, folder_relative_url={params['folder_relative_url']}")
            except Exception as sharepoint_prep_err:
                logger.info(f"[SharePoint] FileUploadable.from_path failed: type={type(sharepoint_prep_err).__name__}, message={sharepoint_prep_err}")
                import traceback
                logger.info(f"[SharePoint] Traceback: {traceback.format_exc()}")
                # Diagnose staging upload: Composio uploads file to presigned S3 URL; failure is often 413 or timeout
                try:
                    from composio.exceptions import ErrorUploadingFile as ComposioErrorUploadingFile
                    if isinstance(sharepoint_prep_err, ComposioErrorUploadingFile):
                        import hashlib
                        import requests
                        from pathlib import Path
                        from composio.utils import mimetypes as composio_mimetypes
                        _FILE_UPLOAD_PATH = "/api/v3/files/upload/request"
                        _CHUNK = 1024 * 1024
                        p = Path(temp_file_path)
                        md5 = hashlib.md5()
                        with p.open("rb") as fp:
                            while True:
                                chunk = fp.read(_CHUNK)
                                if not chunk:
                                    break
                                md5.update(chunk)
                        md5_hex = md5.hexdigest()
                        mimetype = composio_mimetypes.guess(file=p)
                        logger.info(f"[SharePoint] Diagnostic: file_size={p.stat().st_size}, md5={md5_hex}, mimetype={mimetype}")
                        presigned_resp = composio.client.post(
                            path=_FILE_UPLOAD_PATH,
                            body={
                                "md5": md5_hex,
                                "filename": p.name,
                                "mimetype": mimetype,
                                "tool_slug": "SHARE_POINT_UPLOAD_FILE",
                                "toolkit_slug": "SHARE_POINT",
                            },
                        )
                        logger.info(f"[SharePoint] Diagnostic: presigned request response type={type(presigned_resp).__name__}, value={presigned_resp}")
                        put_url = getattr(presigned_resp, "new_presigned_url", None) or (presigned_resp.get("new_presigned_url") if isinstance(presigned_resp, dict) else None)
                        if put_url:
                            logger.info(f"[SharePoint] Diagnostic: PUT to presigned URL (first 80 chars): {str(put_url)[:80]}...")
                            with p.open("rb") as data:
                                put_resp = requests.put(put_url, data=data, timeout=120)
                            logger.info(f"[SharePoint] Diagnostic: PUT status_code={put_resp.status_code}, reason={put_resp.reason}")
                            logger.info(f"[SharePoint] Diagnostic: PUT response body (first 500 chars): {put_resp.text[:500] if put_resp.text else '(empty)'}")
                            if put_resp.status_code not in (200, 201, 204):
                                logger.info(f"[SharePoint] Diagnostic: Full PUT response headers: {dict(put_resp.headers)}")
                        else:
                            logger.info(f"[SharePoint] Diagnostic: No new_presigned_url in presigned response")
                except Exception as diag_err:
                    logger.info(f"[SharePoint] Diagnostic failed: {type(diag_err).__name__}: {diag_err}")
                    import traceback as tb2
                    logger.info(f"[SharePoint] Diagnostic traceback: {tb2.format_exc()}")
                return {
                    "success": False,
                    "message": f"Failed to prepare file for SharePoint upload: {sharepoint_prep_err}",
                    "cloud_url": None,
                    "raw_response": None,
                }
        
        # Execute the action using composio.tools.execute()
        logger.info(f"[Composio Upload] Executing action: slug={action_name}, user_id={user_id}")
        if provider == "sharepoint":
            logger.info(f"[SharePoint] tools.execute arguments: slug={action_name}, user_id={user_id}, params_keys={list(params.keys())}")
        try:
            result = composio.tools.execute(
                slug=action_name,
                arguments=params,
                user_id=user_id,
                dangerously_skip_version_check=True
            )
        except Exception as api_err:
            err_str = str(api_err)
            if provider == "sharepoint":
                logger.info(f"[SharePoint] tools.execute raised: type={type(api_err).__name__}, message={err_str}")
                import traceback
                logger.info(f"[SharePoint] Traceback: {traceback.format_exc()}")
            if "no connected account" in err_str.lower() or "connectedaccountnotfound" in err_str.lower():
                return {
                    "success": False,
                    "message": "No connected account found for this provider. Please connect your account and try again.",
                    "cloud_url": None,
                    "raw_response": None,
                }
            raise
        logger.info(f"[Composio Upload] Raw result type: {type(result).__name__}, result={result}")
        if provider == "sharepoint":
            logger.info(f"[SharePoint] Full raw result: {result}")
            if isinstance(result, dict):
                logger.info(f"[SharePoint] result keys: {list(result.keys())}")
                for k, v in result.items():
                    logger.info(f"[SharePoint] result[{k}]: {v}")
            elif hasattr(result, "__dict__"):
                logger.info(f"[SharePoint] result attributes: {list(result.__dict__.keys())}")
        
        # Parse the result
        if result:
            # Check for success indicators
            result_data = result if isinstance(result, dict) else (result.data if hasattr(result, 'data') else str(result))
            if provider == "sharepoint":
                logger.info(f"[SharePoint] result_data type: {type(result_data).__name__}")
                if isinstance(result_data, dict):
                    logger.info(f"[SharePoint] result_data keys: {list(result_data.keys())}")
                    logger.info(f"[SharePoint] result_data.successful: {result_data.get('successful')}")
                    logger.info(f"[SharePoint] result_data.error: {result_data.get('error')}")
                    logger.info(f"[SharePoint] result_data.data: {result_data.get('data')}")
                    logger.info(f"[SharePoint] result_data.message: {result_data.get('message')}")
                    logger.info(f"[SharePoint] result_data.status_code: {result_data.get('status_code')}")
            
            # Extract cloud URL from response
            cloud_url = None
            if isinstance(result_data, dict):
                # Check for error in response first
                if result_data.get('error') or result_data.get('successful') == False:
                    error_msg = result_data.get('error') or result_data.get('message', 'Upload failed')
                    if provider == "sharepoint":
                        logger.info(f"[SharePoint] Upload failed (API): error_msg={error_msg}, status_code={result_data.get('status_code')}, result_data_keys={list(result_data.keys())}")
                    return {
                        "success": False,
                        "message": str(error_msg),
                        "cloud_url": None,
                        "raw_response": result_data
                    }
                
                # Get data from nested response if present
                data = result_data.get('data', result_data)
                if provider == "sharepoint":
                    logger.info(f"[SharePoint] nested data: {data}")
                
                # Google Drive URLs
                cloud_url = data.get('webViewLink') or data.get('webContentLink')
                # OneDrive URLs  
                if not cloud_url:
                    cloud_url = data.get('webUrl') or data.get('@microsoft.graph.downloadUrl')
                # SharePoint URLs
                if not cloud_url:
                    cloud_url = data.get('ServerRelativeUrl') or data.get('LinkingUri')
                if provider == "sharepoint":
                    logger.info(f"[SharePoint] extracted cloud_url: {cloud_url}")
            
            if provider == "sharepoint":
                logger.info(f"[SharePoint] Upload succeeded: filename={filename}, cloud_url={cloud_url}")
            return {
                "success": True,
                "message": f"File '{filename}' uploaded successfully to {provider.replace('_', ' ').title()}",
                "cloud_url": cloud_url,
                "raw_response": result_data
            }
        else:
            if provider == "sharepoint":
                logger.info("[SharePoint] No result returned from Composio (result is falsy)")
            return {
                "success": False,
                "message": "No response from Composio",
                "cloud_url": None,
                "raw_response": None
            }
            
    except Exception as e:
        logger.info(f"[Composio Upload] Exception: type={type(e).__name__}, message={str(e)}")
        if provider == "sharepoint":
            logger.info(f"[SharePoint] Upload failed (exception): type={type(e).__name__}, message={str(e)}")
        import traceback
        logger.info(f"[Composio Upload] Traceback: {traceback.format_exc()}")
        return {
            "success": False,
            "message": str(e),
            "cloud_url": None,
            "raw_response": None
        }
    finally:
        # Clean up temp file
        if temp_file_path and os.path.exists(temp_file_path):
            try:
                os.unlink(temp_file_path)
                logger.info(f"[Composio Upload] Cleaned up temp file: {temp_file_path}")
            except Exception as cleanup_error:
                logger.info(f"[Composio Upload] Failed to clean up temp file: {cleanup_error}")
