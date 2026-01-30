"""
InfoFinder - FastAPI Application

Production entry point for the Allyra InfoFinder.
Integrates Google ADK Runners, Session Management, and Memory Services.
"""

import logging
import os
import re
import uuid
import base64
from contextlib import asynccontextmanager
from typing import Optional, List

from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from pydantic import BaseModel
from dotenv import load_dotenv

# ADK Imports
# Note: VertexAiMemoryBankService requires google-adk >= 1.21.0 (latest as of Dec 2025)
# If import fails, upgrade with: pip install --upgrade 'google-adk>=1.21.0'
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService, VertexAiSessionService, DatabaseSessionService
from google.adk.memory import VertexAiMemoryBankService
from google.adk.tools.preload_memory_tool import PreloadMemoryTool
from google.genai import types

# Project Imports
from agent.agent import get_agent_for_user, clear_agent_cache
from config.config import DATABASE_URL, GEMINI_API_KEY

# Configure Logging - use explicit handler to ensure logs appear with uvicorn
logger = logging.getLogger("InfoFinder")
logger.setLevel(logging.INFO)
# Remove any existing handlers to avoid duplicates
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setLevel(logging.INFO)
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
    handler.setFormatter(formatter)
    logger.addHandler(handler)
# Prevent propagation to root logger to avoid duplicate logs
logger.propagate = False

# Load Env
load_dotenv()

# Set Google Application Credentials if service account key exists
# This ensures Vertex AI services use the service account for authentication
service_account_path = os.path.join(os.path.dirname(__file__), "service-account-key.json")
if os.path.exists(service_account_path):
    # Set GOOGLE_APPLICATION_CREDENTIALS if not already set
    if not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = service_account_path
        logger.info(f"📁 Using service account: {service_account_path}")
    else:
        logger.info(f"📁 GOOGLE_APPLICATION_CREDENTIALS already set, service account available at: {service_account_path}")
    
    # Try to read project_id from service account key if GOOGLE_CLOUD_PROJECT is not set
    # Also validate the JSON file is valid
    if not os.environ.get("GOOGLE_CLOUD_PROJECT"):
        try:
            import json
            with open(service_account_path, 'r', encoding='utf-8') as f:
                sa_data = json.load(f)
                project_id = sa_data.get('project_id')
                if project_id:
                    os.environ["GOOGLE_CLOUD_PROJECT"] = project_id
                    logger.info(f"📁 Set GOOGLE_CLOUD_PROJECT from service account: {project_id}")
                else:
                    logger.warning("⚠️  Service account key does not contain project_id")
        except json.JSONDecodeError as e:
            logger.error(f"❌ Invalid JSON in service account key file: {e}")
            logger.error(f"   File: {service_account_path}")
            logger.error(f"   Please check the file format and ensure it's valid JSON")
        except Exception as e:
            logger.warning(f"⚠️  Could not read project_id from service account key: {e}")
elif not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
    logger.warning("⚠️  No service account key found and GOOGLE_APPLICATION_CREDENTIALS not set. Vertex AI services may fail.")

# Global Services (Initialized in lifespan)
_session_service = None
_memory_service = None

# Global Provider Configuration Cache
# Maps "{user_id}_{organization_id}" -> {"providers": [...], "session_id": "..."}
_provider_config_cache: dict = {}

# Pending upload: when user says "upload" without provider we store file_url here;
# on next request (no file_url) we use this if the user names a provider.
# Key: "{user_id}_{session_id}", Value: file_url
_pending_upload_file_url: dict = {}

# --- Configuration Constants ---
GOOGLE_CLOUD_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT")
VERTEX_AI_LOCATION = os.getenv("VERTEX_AI_LOCATION", "us-central1")
VERTEX_AI_AGENT_ENGINE_ID = os.getenv("VERTEX_AI_AGENT_ENGINE_ID")

# App name must be Vertex AI compatible: lowercase, letters, numbers, hyphens only
APP_NAME = "allyra-infofinder"


# --- Middleware ---

class BlockWebSocketMiddleware(BaseHTTPMiddleware):
    """Middleware to block all WebSocket connection attempts."""
    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith("/ws/"):
            return Response(content="WebSocket connections are not supported", status_code=404)
        return await call_next(request)

# --- Lifecycle Manager ---

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Initializes infrastructure services on startup.
    Strategy: Vertex AI > Database > In-Memory
    """
    global _session_service, _memory_service

    # Import here to get tool count
    from tools.registry import get_all_toolkit_objects
    
    print("")
    print("=" * 60)
    print("🚀 Initializing InfoFinder Infrastructure...")
    print("=" * 60)
    print(f"   Model: gemini-2.5-flash")
    print(f"   Tools Configured: {len(get_all_toolkit_objects())} (Google Drive, OneDrive, SharePoint, RAG)")
    print(f"   App Name: {APP_NAME}")
    print("=" * 60)
    print("🔧 ENVIRONMENT CONFIGURATION:")
    print(f"   GOOGLE_CLOUD_PROJECT: {'✅ ' + GOOGLE_CLOUD_PROJECT if GOOGLE_CLOUD_PROJECT else '❌ NOT SET'}")
    print(f"   VERTEX_AI_LOCATION: {'✅ ' + VERTEX_AI_LOCATION if VERTEX_AI_LOCATION else '❌ NOT SET'}")
    print(f"   VERTEX_AI_AGENT_ENGINE_ID: {'✅ ' + VERTEX_AI_AGENT_ENGINE_ID if VERTEX_AI_AGENT_ENGINE_ID else '❌ NOT SET'}")
    print(f"   DATABASE_URL: {'✅ SET' if DATABASE_URL else '❌ NOT SET'}")
    print(f"   GEMINI_API_KEY: {'✅ SET' if GEMINI_API_KEY else '❌ NOT SET'}")
    print("=" * 60)

    # 1. Initialize Session & Memory Services
    # Priority 1: Vertex AI (Best for Scalability & Long-term Memory)
    if GOOGLE_CLOUD_PROJECT and VERTEX_AI_AGENT_ENGINE_ID:
        print("🔄 Attempting to initialize Vertex AI services...")
        print(f"   Project: {GOOGLE_CLOUD_PROJECT}")
        print(f"   Location: {VERTEX_AI_LOCATION}")
        print(f"   Agent Engine ID: {VERTEX_AI_AGENT_ENGINE_ID}")
        
        # Initialize Session Service
        try:
            print("🔄 Initializing VertexAiSessionService...")
            _session_service = VertexAiSessionService(
                project=GOOGLE_CLOUD_PROJECT,
                location=VERTEX_AI_LOCATION,
                agent_engine_id=VERTEX_AI_AGENT_ENGINE_ID
            )
            print(f"✅ VertexAiSessionService initialized successfully!")
            print(f"   Type: {type(_session_service).__name__}")
        except Exception as e:
            print(f"❌ Failed to initialize VertexAiSessionService: {e}")
            import traceback
            traceback.print_exc()
            _session_service = None
        
        # Initialize Memory Bank Service
        try:
            print("🔄 Initializing VertexAiMemoryBankService...")
            _memory_service = VertexAiMemoryBankService(
                project=GOOGLE_CLOUD_PROJECT,
                location=VERTEX_AI_LOCATION,
                agent_engine_id=VERTEX_AI_AGENT_ENGINE_ID
            )
            print(f"✅ VertexAiMemoryBankService initialized successfully!")
            print(f"   Type: {type(_memory_service).__name__}")
        except Exception as e:
            print(f"❌ Failed to initialize VertexAiMemoryBankService: {e}")
            import traceback
            traceback.print_exc()
            _memory_service = None
    else:
        print("⚠️  Vertex AI services SKIPPED - Missing required environment variables:")
        if not GOOGLE_CLOUD_PROJECT:
            print("   - GOOGLE_CLOUD_PROJECT is not set")
        if not VERTEX_AI_AGENT_ENGINE_ID:
            print("   - VERTEX_AI_AGENT_ENGINE_ID is not set")

    # Priority 2: Database
    if not _session_service and DATABASE_URL:
        try:
            logger.info(f"✅ Using Database Session Storage")
            _session_service = DatabaseSessionService(db_url=DATABASE_URL)
        except Exception as e:
            logger.error(f"❌ Failed to initialize Database Session: {e}")

    # Priority 3: In-Memory
    if not _session_service:
        logger.warning("⚠️  No persistent storage configured. Using In-Memory Sessions (Data lost on restart).")
        _session_service = InMemorySessionService()

    # --- Final Status Summary ---
    print("")
    print("=" * 60)
    print("📊 INITIALIZATION SUMMARY")
    print("=" * 60)
    if isinstance(_session_service, VertexAiSessionService):
        print(f"✅ Using Vertex AI Session Storage (Project: {GOOGLE_CLOUD_PROJECT})")
    else:
        print(f"   Session Service: {type(_session_service).__name__}")
    
    if _memory_service:
        print(f"✅ Using Vertex AI Memory Bank")
        print(f"   -> Memory Tool will be injected into Agent")
    else:
        print(f"⚠️  Memory Bank: DISABLED")
    
    print("=" * 60)
    print("✅ InfoFinder Ready!")
    print("=" * 60)
    print("")

    yield

    logger.info("🛑 Shutting down services...")
    _session_service = None
    _memory_service = None

# --- FastAPI App Setup ---

app = FastAPI(
    title="Allyra InfoFinder",
    description="Enterprise RAG Agent with Composio & Gemini File Search",
    version="2.0.0",
    lifespan=lifespan
)

app.add_middleware(BlockWebSocketMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Models ---

class ChatRequest(BaseModel):
    query: str
    user_id: str
    organization_id: str
    session_id: Optional[str] = None
    file_url: Optional[str] = None  # S3 or other URL; when present, upload-to-cloud is handled via chat

class ChatResponse(BaseModel):
    response: str
    session_id: str

class ProviderRequest(BaseModel):
    user_id: str
    provider: List[str]
    organization_id: str

class ProviderResponse(BaseModel):
    success: bool
    user_id: str
    provider: List[str]
    organization_id: str
    session_id: str
    message: str

# --- Helper Functions ---

def generate_vertex_session_id() -> str:
    """
    Generate a Vertex AI compatible session ID.
    Vertex AI requires session IDs to:
    - Start with a lowercase letter
    - Contain only lowercase letters, numbers, and hyphens
    - Be between 4-63 characters
    """
    # Prefix with 's-' to ensure it starts with a letter, then add UUID
    return f"s-{uuid.uuid4().hex[:32]}"


def sanitize_vertex_id(value: str) -> str:
    """
    Sanitize a string to be Vertex AI compatible.
    - Lowercase
    - Replace invalid chars with hyphens
    - Ensure starts with a letter
    """
    # Lowercase and replace non-alphanumeric with hyphens
    sanitized = re.sub(r'[^a-z0-9-]', '-', value.lower())
    # Ensure starts with a letter
    if sanitized and not sanitized[0].isalpha():
        sanitized = 's-' + sanitized
    # Truncate to 63 chars
    return sanitized[:63]


def get_runner_for_request(user_id: str, allowed_providers: list = None) -> Runner:
    """
    Creates a Runner specifically for this user.
    Uses get_agent_for_user (dynamic) and injects the global Memory Service.
    
    Args:
        user_id: The user ID
        allowed_providers: Optional list of allowed provider names for this user/organization
    """
    # 1. Get the Agent configured with this User's Tools (Composio + RAG)
    agent = get_agent_for_user(user_id, allowed_providers=allowed_providers)

    # 2. Inject Memory Tool if available (and not already present)
    if _memory_service:
        # Check if tool already exists to avoid duplicates
        has_memory = any(isinstance(t, PreloadMemoryTool) for t in agent.tools)
        if not has_memory:
            # We don't pass memory_service into __init__ for PreloadMemoryTool in newer ADK versions,
            # it's often handled by the runner, but if explicit injection is needed:
            memory_tool = PreloadMemoryTool() 
            agent.tools.append(memory_tool)
            logger.info(f"🧠 Injected PreloadMemoryTool for user {user_id}")

    # 3. Return the Runner
    return Runner(
        agent=agent,
        app_name=APP_NAME,
        session_service=_session_service,
        memory_service=_memory_service 
    )

async def save_memory_background(session_id: str, user_id: str):
    """Background task to consolidate conversation into Long-Term Memory."""
    if _memory_service and _session_service:
        try:
            session = await _session_service.get_session(
                app_name=APP_NAME,
                user_id=user_id,
                session_id=session_id
            )
            if session:
                await _memory_service.add_session_to_memory(session=session)
                print(f"🧠 [Memory] Session {session_id} committed to long-term memory.")
        except Exception as e:
            print(f"⚠️ [Memory] Failed to save: {e}")


async def format_response_as_markdown(response_text: str) -> str:
    """
    Post-process the agent's response to ensure proper Markdown formatting.
    Uses Gemini to clean up and format the response.
    """
    if not response_text or len(response_text.strip()) < 10:
        return response_text
    
    try:
        from google import genai
        
        client = genai.Client(api_key=GEMINI_API_KEY)
        
        format_prompt = f"""Convert the following text into clean, well-formatted Markdown. 

Rules:
1. Use proper Markdown syntax (## for headings, - or * for bullets, **bold**, *italic*, etc.)
2. Structure the content with appropriate headings if the content is long
3. Use bullet points or numbered lists where appropriate
4. Keep the original meaning and content intact - do not add or remove information
5. If the text is already well-formatted, return it as-is with minimal changes
6. Do not add any preamble like "Here is the formatted text" - just return the formatted content
7. Preserve any citations or source references

Text to format:
{response_text}

Formatted Markdown:"""

        result = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=format_prompt
        )
        
        formatted_text = result.text
        if formatted_text and len(formatted_text.strip()) > 0:
            logger.info(f"[FORMAT] Response formatted as Markdown ({len(response_text)} -> {len(formatted_text)} chars)")
            return formatted_text.strip()
        else:
            return response_text
            
    except Exception as e:
        logger.warning(f"[FORMAT] Failed to format response as Markdown: {e}")
        return response_text


# --- Endpoints ---

@app.get("/")
async def root():
    return {
        "status": "online",
        "agent": "InfoFinder",
        "storage": type(_session_service).__name__,
        "memory_service": type(_memory_service).__name__ if _memory_service else "Disabled"
    }

@app.get("/health")
async def health_check():
    return {"status": "healthy"}

@app.post("/api/clear-cache")
async def clear_cache():
    """
    Clear the agent cache to reload prompts and tools.
    Useful after updating system prompts or provider configuration.
    """
    clear_agent_cache()
    print("[Cache] ✅ Agent cache cleared - new agents will use updated prompts")
    return {"status": "success", "message": "Agent cache cleared"}

@app.post("/api/provider", response_model=ProviderResponse)
async def provider_endpoint(request: ProviderRequest):
    """
    Provider Configuration Endpoint.
    
    Accepts a user_id, list of providers, and an organization ID.
    Stores the provider configuration in the user's session via VertexAiSessionService.
    """
    user_id = sanitize_vertex_id(request.user_id)
    
    logger.info(f"[Provider] User: {user_id} | Providers: {request.provider} | Org: {request.organization_id}")
    
    # Generate a dedicated session ID for provider config
    provider_session_id = f"provider-config-{sanitize_vertex_id(request.organization_id)}"
    
    try:
        # Try to get existing session or create new one
        session = None
        try:
            session = await _session_service.get_session(
                app_name=APP_NAME,
                user_id=user_id,
                session_id=provider_session_id
            )
            logger.info(f"[Provider] Retrieved existing provider session: {provider_session_id}")
        except Exception:
            pass
        
        if not session:
            # Create new session for provider configuration
            if isinstance(_session_service, VertexAiSessionService):
                session = await _session_service.create_session(
                    app_name=APP_NAME,
                    user_id=user_id,
                )
                provider_session_id = session.id
            else:
                session = await _session_service.create_session(
                    app_name=APP_NAME,
                    user_id=user_id,
                    session_id=provider_session_id,
                )
            logger.info(f"[Provider] Created new provider session: {provider_session_id}")
        
        # Store provider configuration in session state
        provider_config = {
            "provider": request.provider,
            "organization_id": request.organization_id,
            "configured_at": str(uuid.uuid4())  # Timestamp marker
        }
        
        # Update session state with provider config
        if hasattr(session, 'state') and session.state is not None:
            session.state["provider_config"] = provider_config
        else:
            # For sessions without mutable state, we store via session service
            pass
        
        # Store in global cache for quick access during chat
        cache_key = f"{user_id}_{sanitize_vertex_id(request.organization_id)}"
        _provider_config_cache[cache_key] = {
            "providers": [p.lower().strip() for p in request.provider],  # Normalize provider names
            "session_id": provider_session_id,
            "organization_id": request.organization_id
        }
        
        logger.info(f"[Provider] ✅ Provider config stored in session: {provider_session_id}")
        logger.info(f"[Provider] ✅ Provider config cached with key: {cache_key}")
        logger.info(f"[Provider] Config: {provider_config}")
        
        # Clear agent cache to ensure new provider config is used in next chat request
        clear_agent_cache()
        logger.info(f"[Provider] ✅ Agent cache cleared to apply new provider configuration")
        
        return ProviderResponse(
            success=True,
            user_id=user_id,
            provider=request.provider,
            organization_id=request.organization_id,
            session_id=provider_session_id,
            message=f"Providers {request.provider} configured for organization '{request.organization_id}' and stored in session"
        )
        
    except Exception as e:
        logger.error(f"[Provider] Failed to store provider config: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to store provider configuration: {str(e)}"
        )


class RemoveRequest(BaseModel):
    user_id: str
    organization_id: str
    session_id: str

class RemoveResponse(BaseModel):
    success: bool
    user_id: str
    organization_id: str
    session_id: str
    message: str


class GetProviderRequest(BaseModel):
    user_id: str
    organization_id: str

class GetProviderResponse(BaseModel):
    success: bool
    user_id: str
    organization_id: str
    provider: Optional[List[str]] = None
    message: str


@app.post("/api/get_provider", response_model=GetProviderResponse)
async def get_provider_endpoint(request: GetProviderRequest):
    """
    Get Provider Configuration Endpoint.
    
    Retrieves the provider configuration stored for the given user_id and organization_id.
    """
    user_id = sanitize_vertex_id(request.user_id)
    
    logger.info(f"[GetProvider] User: {user_id} | Org: {request.organization_id}")
    
    try:
        # Get from cache using user_id and organization_id
        cache_key = f"{user_id}_{sanitize_vertex_id(request.organization_id)}"
        
        if cache_key in _provider_config_cache:
            cached_config = _provider_config_cache[cache_key]
            logger.info(f"[GetProvider] ✅ Found in cache: {cached_config}")
            return GetProviderResponse(
                success=True,
                user_id=user_id,
                organization_id=request.organization_id,
                provider=cached_config.get("providers", []),
                message="Provider configuration retrieved successfully"
            )
        
        # Not found in cache
        logger.info(f"[GetProvider] No provider config found for key: {cache_key}")
        return GetProviderResponse(
            success=False,
            user_id=user_id,
            organization_id=request.organization_id,
            provider=None,
            message=f"No provider configuration found for user '{user_id}' and organization '{request.organization_id}'"
        )
        
    except Exception as e:
        logger.error(f"[GetProvider] Failed to get provider config: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to retrieve provider configuration: {str(e)}"
        )


@app.post("/api/remove", response_model=RemoveResponse)
async def remove_endpoint(request: RemoveRequest):
    """
    Remove Provider Configuration Endpoint.
    
    Removes all provider configuration stored for the given user_id, organization_id, and session_id.
    The session_id must be the one returned from the /api/provider endpoint.
    """
    user_id = sanitize_vertex_id(request.user_id)
    session_id = request.session_id
    
    logger.info(f"[Remove] User: {user_id} | Org: {request.organization_id} | Session: {session_id}")
    
    try:
        # Try to get the existing session using the provided session_id
        session = None
        try:
            session = await _session_service.get_session(
                app_name=APP_NAME,
                user_id=user_id,
                session_id=session_id
            )
            logger.info(f"[Remove] Found session: {session_id}")
        except Exception as e:
            logger.info(f"[Remove] Session not found: {e}")
        
        if not session:
            logger.info(f"[Remove] No provider config found for session: {session_id}")
            return RemoveResponse(
                success=False,
                user_id=user_id,
                organization_id=request.organization_id,
                session_id=session_id,
                message=f"No provider configuration found for session '{session_id}'"
            )
        
        # Delete the session to remove all stored provider config
        try:
            await _session_service.delete_session(
                app_name=APP_NAME,
                user_id=user_id,
                session_id=session_id
            )
            logger.info(f"[Remove] ✅ Provider config deleted for session: {session_id}")
        except Exception as delete_error:
            logger.warning(f"[Remove] Could not delete session: {delete_error}")
            # If delete method doesn't exist, try clearing the state
            if hasattr(session, 'state') and session.state is not None:
                session.state.clear()
                logger.info(f"[Remove] ✅ Provider config cleared from session state")
        
        # Remove from global cache
        cache_key = f"{user_id}_{sanitize_vertex_id(request.organization_id)}"
        if cache_key in _provider_config_cache:
            del _provider_config_cache[cache_key]
            logger.info(f"[Remove] ✅ Provider config removed from cache: {cache_key}")
        
        return RemoveResponse(
            success=True,
            user_id=user_id,
            organization_id=request.organization_id,
            session_id=session_id,
            message=f"Provider configuration for organization '{request.organization_id}' has been removed"
        )
        
    except Exception as e:
        logger.error(f"[Remove] Failed to remove provider config: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to remove provider configuration: {str(e)}"
        )


def get_allowed_providers(user_id: str, organization_id: str) -> tuple[list, bool]:
    """
    Get allowed providers for a user/organization from cache.
    
    Returns:
        Tuple of (list of allowed providers, whether config exists)
    """
    cache_key = f"{user_id}_{sanitize_vertex_id(organization_id)}"
    if cache_key in _provider_config_cache:
        return _provider_config_cache[cache_key]["providers"], True
    return [], False


def check_provider_access(query: str, allowed_providers: list) -> tuple[bool, str, list]:
    """
    Check if the query is requesting a provider connection and if it's allowed.
    
    Args:
        query: The user's query
        allowed_providers: List of allowed provider names (lowercase)
        
    Returns:
        Tuple of (is_allowed, requested_provider, allowed_providers)
    """
    query_lower = query.lower()
    
    # Common provider names and their variations
    provider_patterns = {
        "google drive": ["google drive", "googledrive", "gdrive", "google-drive"],
        "onedrive": ["onedrive", "one drive", "one-drive", "microsoft onedrive"],
        "sharepoint": ["sharepoint", "share point", "share-point", "microsoft sharepoint"],
    }
    
    # Check if query is about connecting to a provider
    connection_keywords = ["connect", "link", "authenticate", "login", "sign in", "access", "authorize"]
    is_connection_request = any(keyword in query_lower for keyword in connection_keywords)
    
    if not is_connection_request:
        return True, None, allowed_providers
    
    # Find which provider is being requested
    requested_provider = None
    for provider_name, patterns in provider_patterns.items():
        if any(pattern in query_lower for pattern in patterns):
            requested_provider = provider_name
            break
    
    if not requested_provider:
        # Not a specific provider connection request
        return True, None, allowed_providers
    
    # Check if requested provider is in allowed list
    for allowed in allowed_providers:
        allowed_normalized = allowed.lower().strip()
        if requested_provider in allowed_normalized or allowed_normalized in requested_provider:
            return True, requested_provider, allowed_providers
        # Also check against patterns
        if any(pattern in allowed_normalized for pattern in provider_patterns.get(requested_provider, [])):
            return True, requested_provider, allowed_providers
    
    return False, requested_provider, allowed_providers


def normalize_provider_name(provider: str) -> str:
    """Normalize provider string to canonical form: google_drive, onedrive, sharepoint."""
    provider_lower = provider.lower().strip().replace("_", " ").replace("-", " ")
    provider_mapping = {
        "google drive": "google_drive",
        "googledrive": "google_drive",
        "gdrive": "google_drive",
        "onedrive": "onedrive",
        "one drive": "onedrive",
        "sharepoint": "sharepoint",
        "share point": "sharepoint",
    }
    return provider_mapping.get(provider_lower, provider_lower.replace(" ", "_"))


def extract_provider_from_query(query: str) -> Optional[str]:
    """
    Use LLM to extract cloud storage provider from user query (e.g. OneDrive, Google Drive, SharePoint).
    Returns canonical name: google_drive, onedrive, or sharepoint; or None if no provider mentioned.
    """
    if not query or not query.strip():
        return None
    try:
        from google import genai
        client = genai.Client(api_key=GEMINI_API_KEY)
        prompt = """From the user message below, extract ONLY the cloud storage provider name if they want to upload or use one.
Allowed providers: Google Drive, OneDrive, SharePoint.
Reply with exactly one of: google_drive, onedrive, sharepoint
If no specific provider is mentioned, reply with: none

User message:
"""
        result = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt + query.strip()
        )
        text = (result.text or "").strip().lower()
        if not text or text == "none":
            return None
        # Check onedrive/sharepoint before "drive" so "onedrive" isn't misclassified as google_drive
        if "onedrive" in text or "one drive" in text:
            return "onedrive"
        if "sharepoint" in text or "share point" in text:
            return "sharepoint"
        if "google" in text or "drive" in text:
            return "google_drive"
        return None
    except Exception as e:
        logger.warning(f"[EXTRACT_PROVIDER] LLM extraction failed: {e}")
        return None


def download_file_from_url(url: str) -> tuple[Optional[bytes], str, str]:
    """
    Download file from URL (e.g. S3). Returns (content, filename, content_type).
    On error, content is None and filename/content_type may be empty.
    """
    import requests
    try:
        resp = requests.get(url, timeout=120, stream=True)
        resp.raise_for_status()
        content = resp.content
        content_type = resp.headers.get("content-type", "application/octet-stream").split(";")[0].strip()
        filename = "uploaded_file"
        if "content-disposition" in resp.headers:
            cd = resp.headers["content-disposition"]
            if "filename=" in cd:
                filename = cd.split("filename=")[-1].strip('"\' \n').strip()
        if filename == "uploaded_file" and url:
            from urllib.parse import urlparse, unquote
            path = urlparse(url).path
            if path and "/" in path:
                filename = unquote(path.rsplit("/", 1)[-1]) or filename
        if not filename or filename == "uploaded_file":
            ext = ".pdf" if "pdf" in content_type else ".bin"
            filename = f"uploaded_file{ext}"
        logger.info(f"[DOWNLOAD] Success: url={url[:80]}..., filename={filename}, size_bytes={len(content)}, content_type={content_type}")
        return content, filename, content_type
    except Exception as e:
        logger.warning(f"[DOWNLOAD] Failed to download from URL: {e}")
        return None, "", ""


def is_provider_allowed(normalized_provider: str, allowed_providers: List[str]) -> bool:
    """Check if normalized provider (google_drive/onedrive/sharepoint) is in allowed list."""
    allowed_normalized = [normalize_provider_name(p) for p in allowed_providers]
    return normalized_provider in allowed_normalized


@app.post("/api/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest, background_tasks: BackgroundTasks):
    """
    Main Chat Endpoint.
    Handles RAG, Tool Execution, and Memory via the ADK Runner.
    """
    user_id = sanitize_vertex_id(request.user_id)
    organization_id = request.organization_id
    
    # Log incoming request details
    logger.info("=" * 60)
    logger.info("[REQUEST] Incoming chat request")
    logger.info(f"[REQUEST] user_id: {request.user_id} -> sanitized: {user_id}")
    logger.info(f"[REQUEST] organization_id: {organization_id}")
    logger.info(f"[REQUEST] session_id: {request.session_id}")
    logger.info(f"[REQUEST] query length: {len(request.query)} chars")
    logger.info(f"[REQUEST] query: {request.query}")
    
    # Get allowed providers for this user/organization
    allowed_providers, has_provider_config = get_allowed_providers(user_id, organization_id)
    logger.info(f"[PROVIDER] Has config: {has_provider_config}, Allowed: {allowed_providers}")
    
    # --- Upload from file_url (S3 URL): single chat endpoint handles upload ---
    # Session id for this request (client must send same session_id on follow-up so we can find pending file_url)
    session_id_for_upload = (request.session_id or "").strip() or generate_vertex_session_id()

    file_url = (request.file_url or "").strip()
    # If no file_url in request, check for pending upload from previous "Which provider?" step
    pending_key = f"{user_id}_{session_id_for_upload}" if session_id_for_upload else None
    if not file_url and pending_key:
        file_url = _pending_upload_file_url.get(pending_key)
        if file_url:
            logger.info(f"[UPLOAD] Using pending file_url from previous message: {file_url[:80]}...")

    if file_url and file_url.startswith(("http://", "https://")):
        logger.info(f"[UPLOAD] Entering upload flow: file_url={file_url[:80]}..., has_provider_config={has_provider_config}, allowed_providers={allowed_providers}, session_id_for_upload={session_id_for_upload}")
        if not has_provider_config or not allowed_providers:
            logger.info("[UPLOAD] Skipping upload: no provider config or no allowed providers; returning 'connect provider' message")
            return ChatResponse(
                response="No cloud storage connected. Please connect a provider first (e.g. via your organization settings), then try again.",
                session_id=session_id_for_upload
            )
        # Use LLM to extract provider from query when both query and file_url are given
        extracted_provider = extract_provider_from_query(request.query) if request.query else None
        logger.info(f"[UPLOAD] Extracted provider from query: {extracted_provider!r} (query={request.query!r})")
        if extracted_provider:
            if not is_provider_allowed(extracted_provider, allowed_providers):
                allowed_list = ", ".join([p.title() for p in allowed_providers])
                logger.info(f"[UPLOAD] Provider not allowed: extracted={extracted_provider}, allowed={allowed_providers}")
                return ChatResponse(
                    response=f"Upload to {extracted_provider.replace('_', ' ').title()} is not available. Your organization allows: {allowed_list}. Please use one of these.",
                    session_id=session_id_for_upload
                )
            # Download from URL and upload to cloud
            logger.info(f"[UPLOAD] Downloading file from URL (provider={extracted_provider})...")
            from agent.composio_mcp import upload_file_to_cloud_storage
            content, filename, content_type = download_file_from_url(file_url)
            if content is None:
                logger.info("[UPLOAD] Download failed: content is None")
                return ChatResponse(
                    response="Could not download the file from the given URL. Please check the link and try again.",
                    session_id=session_id_for_upload
                )
            size_bytes = len(content)
            logger.info(f"[UPLOAD] Downloaded: filename={filename}, size_bytes={size_bytes}, content_type={content_type}")
            logger.info(f"[UPLOAD] Calling upload_file_to_cloud_storage(provider={extracted_provider}, filename={filename}, size_bytes={size_bytes}, user_id={user_id})")
            result = upload_file_to_cloud_storage(
                user_id=user_id,
                provider=extracted_provider,
                file_content=content,
                filename=filename,
                content_type=content_type
            )
            success = result.get("success")
            msg = result.get("message", "")
            cloud_url = result.get("cloud_url")
            logger.info(f"[UPLOAD] Result: success={success}, message={msg[:200] if msg else ''}..., cloud_url={cloud_url}")
            if success:
                if pending_key:
                    _pending_upload_file_url.pop(pending_key, None)  # clear so client doesn't need to send file again
                out_msg = result.get("message", "File uploaded successfully.")
                if cloud_url:
                    out_msg += f" Link: {cloud_url}"
                return ChatResponse(response=out_msg, session_id=session_id_for_upload)
            err_msg = result.get("message", "Upload failed. Please try again.")
            if "no connected account" in err_msg.lower() or "connectedaccountnotfound" in err_msg.lower():
                provider_label = extracted_provider.replace("_", " ").title()
                err_msg = f"Your {provider_label} account isn't connected yet. Please connect it (e.g. via your integration settings) and try again."
            return ChatResponse(
                response=err_msg,
                session_id=session_id_for_upload
            )
        # User said "upload" without specifying provider: store file_url for next request, ask which provider
        pending_key = f"{user_id}_{session_id_for_upload}"
        _pending_upload_file_url[pending_key] = file_url
        formatted = " or ".join([p.title() for p in allowed_providers])
        logger.info(f"[UPLOAD] No provider in query; storing file_url for next message (pending_key={pending_key}), asking user to choose provider: {formatted}")
        return ChatResponse(
            response=f"Which provider should I use to upload this file? You have: {formatted}. Reply with the provider name, e.g. 'OneDrive' or 'Google Drive' (no need to send the file again).",
            session_id=session_id_for_upload
        )
    
    # Check if the query is requesting a provider that's not allowed
    is_allowed, requested_provider, _ = check_provider_access(request.query, allowed_providers)
    
    if not is_allowed and has_provider_config:
        # Provider not in allowed list - return access denied message
        allowed_list = ", ".join([f"'{p}'" for p in allowed_providers]) if allowed_providers else "none"
        logger.info(f"[PROVIDER] Access denied for '{requested_provider}'. Allowed: {allowed_list}")
        
        if allowed_providers:
            # Format provider names with title case for display
            formatted_providers = " and ".join([p.title() for p in allowed_providers])
            formatted_requested = requested_provider.title() if requested_provider else "this service"
            
            deny_message = (
                f"It looks like {formatted_requested} access isn't available. "
                f"Your organization currently supports {formatted_providers} only. "
                f"Please try connecting through one of these services, or contact your organization's owner to request access."
            )
        else:
            formatted_requested = requested_provider.title() if requested_provider else "this service"
            deny_message = (
                f"It looks like {formatted_requested} access isn't available. "
                f"Your organization has not enabled any cloud storage services. "
                f"Please contact your organization's owner to request access."
            )
        
        # Return the denial message without calling the agent
        return ChatResponse(
            response=deny_message,
            session_id=request.session_id or "no-session"
        )
    
    # For VertexAiSessionService, we can't provide our own session_id
    # Vertex AI generates them automatically
    session_id = request.session_id.strip() if request.session_id and request.session_id.strip() else None
    
    # Truncate query for logging
    query_preview = request.query[:50] + "..." if len(request.query) > 50 else request.query
    
    # 1. Initialize Runner
    try:
        logger.info(f"[RUNNER] Initializing runner for user: {user_id}")
        runner = get_runner_for_request(user_id, allowed_providers=allowed_providers if has_provider_config else None)
        logger.info(f"[RUNNER] Runner initialized successfully")
    except Exception as e:
        logger.error(f"[RUNNER] Init Failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Agent initialization failed")

    # 2. Handle Session
    if isinstance(_session_service, VertexAiSessionService):
        logger.info(f"[SESSION] Using VertexAiSessionService")
        if session_id:
            # Try to get existing session
            try:
                session = await _session_service.get_session(
                    app_name=APP_NAME,
                    user_id=user_id,
                    session_id=session_id
                )
                logger.info(f"[SESSION] Retrieved existing session: {session_id}")
            except Exception as e:
                # Session doesn't exist, create new one
                logger.info(f"[SESSION] Session {session_id} not found, creating new one")
                session = await _session_service.create_session(
                    app_name=APP_NAME,
                    user_id=user_id,
                )
                session_id = session.id
                logger.info(f"[SESSION] Created new session: {session_id}")
        else:
            # No session_id provided, create new session
            try:
                session = await _session_service.create_session(
                    app_name=APP_NAME,
                    user_id=user_id,
                )
                session_id = session.id
                logger.info(f"[SESSION] Created new session: {session_id}")
            except Exception as e:
                logger.error(f"[SESSION] Create Error: {e}", exc_info=True)
                raise HTTPException(status_code=500, detail=f"Failed to create session: {e}")
    else:
        # Non-Vertex AI session service (InMemory, Database)
        logger.info(f"[SESSION] Using non-Vertex session service: {type(_session_service).__name__}")
        if not session_id:
            session_id = generate_vertex_session_id()
            logger.info(f"[SESSION] Generated new session_id: {session_id}")
        else:
            logger.info(f"[SESSION] Using provided session_id: {session_id}")
        try:
            session = await _session_service.get_session(
                app_name=APP_NAME,
                user_id=user_id,
                session_id=session_id
            )
            if not session:
                session = await _session_service.create_session(
                    app_name=APP_NAME,
                    user_id=user_id,
                    session_id=session_id
                )
                logger.info(f"[SESSION] Created new session: {session_id}")
            else:
                logger.info(f"[SESSION] Retrieved existing session: {session_id}")
        except Exception as e:
            logger.info(f"[SESSION] Session not found, creating new: {e}")
            session = await _session_service.create_session(
                app_name=APP_NAME,
                user_id=user_id,
                session_id=session_id
            )

    # 3. Execute Run
    logger.info("-" * 40)
    logger.info(f"[EXECUTION] Starting ADK Runner")
    logger.info(f"[EXECUTION] user_id: {user_id}")
    logger.info(f"[EXECUTION] session_id: {session_id}")
    logger.info(f"[EXECUTION] query_preview: {query_preview}")
    
    response_text = ""
    tool_calls_made = []
    events_received = 0
    
    try:
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=types.Content(role="user", parts=[types.Part(text=request.query)])
        ):
            try:
                events_received += 1
                logger.info(f"[EVENT #{events_received}] Type: {type(event).__name__}, is_final: {event.is_final_response()}")
                
                # Debug: Log all event attributes to understand structure
                try:
                    event_attrs = [attr for attr in dir(event) if not attr.startswith('_')]
                    logger.info(f"[EVENT #{events_received}] Available attributes: {', '.join(event_attrs[:10])}...")
                except Exception as e:
                    logger.warning(f"[EVENT #{events_received}] Could not list attributes: {e}")
                
                # Log tool calls and content
                if hasattr(event, 'content') and event.content:
                    logger.info(f"[EVENT #{events_received}] Content role: {event.content.role if hasattr(event.content, 'role') else 'N/A'}")
                    logger.info(f"[EVENT #{events_received}] Parts count: {len(event.content.parts) if event.content.parts else 0}")
                
                for idx, part in enumerate(event.content.parts):
                    if hasattr(part, 'function_call') and part.function_call:
                        tool_name = part.function_call.name
                        tool_args = part.function_call.args if hasattr(part.function_call, 'args') else {}
                        tool_calls_made.append(tool_name)
                        logger.info(f"[TOOL CALL] Function: {tool_name}")
                        logger.info(f"[TOOL CALL] Arguments: {tool_args}")
                    
                    if hasattr(part, 'function_response') and part.function_response:
                        tool_name = part.function_response.name
                        tool_response = part.function_response.response
                        response_str = str(tool_response)
                        logger.info(f"[TOOL RESPONSE] Function: {tool_name}")
                        logger.info(f"[TOOL RESPONSE] Response length: {len(response_str)} chars")
                        logger.info(f"[TOOL RESPONSE] Response preview: {response_str[:500]}...")
                    
                    if hasattr(part, 'text') and part.text:
                        logger.info(f"[EVENT #{events_received}] Part[{idx}] text length: {len(part.text)} chars")
                else:
                    # Log why content extraction failed
                    has_content_attr = hasattr(event, 'content')
                    content_value = getattr(event, 'content', None) if has_content_attr else None
                    logger.warning(f"[EVENT #{events_received}] No content found - hasattr('content'): {has_content_attr}, content value: {content_value}")
                    
                    # Try alternative content extraction methods
                    if hasattr(event, 'message') and event.message:
                        logger.info(f"[EVENT #{events_received}] Found 'message' attribute, trying to extract from message")
                        if hasattr(event.message, 'content') and event.message.content:
                            if hasattr(event.message.content, 'parts') and event.message.content.parts:
                                for idx, part in enumerate(event.message.content.parts):
                                    if hasattr(part, 'text') and part.text:
                                        response_text += part.text
                                        logger.info(f"[EVENT #{events_received}] Extracted text from message.content.parts[{idx}]: {len(part.text)} chars")
                
                # Capture final response - try multiple extraction methods
                if event.is_final_response():
                    logger.info(f"[FINAL RESPONSE] Event is final, attempting to capture response")
                
                # Method 1: Standard content.parts - iterate ALL parts (text might be in parts[1], not parts[0])
                if hasattr(event, 'content') and event.content:
                    logger.info(f"[FINAL RESPONSE] Method 1: Using event.content")
                    if hasattr(event.content, 'parts') and event.content.parts:
                        logger.info(f"[FINAL RESPONSE] Total parts in content: {len(event.content.parts)}")
                        for idx, part in enumerate(event.content.parts):
                            # Log part type for debugging
                            part_type = type(part).__name__
                            logger.info(f"[FINAL RESPONSE] Part[{idx}] type: {part_type}")
                            
                            # Check for text
                            if hasattr(part, 'text') and part.text:
                                response_text += part.text
                                logger.info(f"[FINAL RESPONSE] Extracted text from part[{idx}]: {len(part.text)} chars")
                            
                            # Check for function_call (tool call)
                            if hasattr(part, 'function_call') and part.function_call:
                                logger.info(f"[FINAL RESPONSE] Part[{idx}] has function_call: {getattr(part.function_call, 'name', 'unknown')}")
                            
                            # Check for function_response (tool response)
                            if hasattr(part, 'function_response') and part.function_response:
                                func_name = getattr(part.function_response, 'name', 'unknown')
                                logger.info(f"[FINAL RESPONSE] Part[{idx}] has function_response: {func_name}")
                                # If we have function responses but no text, that might explain empty response
                                if not response_text:
                                    logger.warning(f"[FINAL RESPONSE] Found function_response but no text - agent may have processed tool without generating text")
                    
                    # Also check for function_responses method if available
                    if not response_text and hasattr(event, 'get_function_responses'):
                        try:
                            func_responses = event.get_function_responses()
                            if func_responses:
                                logger.info(f"[FINAL RESPONSE] Found {len(func_responses)} function responses via get_function_responses()")
                                for fr in func_responses:
                                    logger.info(f"[FINAL RESPONSE] Function response: {getattr(fr, 'name', 'unknown')}")
                        except Exception as e:
                            logger.debug(f"[FINAL RESPONSE] get_function_responses() not available or error: {e}")
                
                # Method 2: Try event.message.content.parts
                if not response_text and hasattr(event, 'message') and event.message:
                    logger.info(f"[FINAL RESPONSE] Method 2: Trying event.message.content")
                    if hasattr(event.message, 'content') and event.message.content:
                        if hasattr(event.message.content, 'parts') and event.message.content.parts:
                            for idx, part in enumerate(event.message.content.parts):
                                if hasattr(part, 'text') and part.text:
                                    response_text += part.text
                                    logger.info(f"[FINAL RESPONSE] Extracted text from message part[{idx}]: {len(part.text)} chars")
                
                # Method 3: Try direct text attribute
                if not response_text and hasattr(event, 'text') and event.text:
                    logger.info(f"[FINAL RESPONSE] Method 3: Using event.text directly")
                    response_text = event.text
                    logger.info(f"[FINAL RESPONSE] Extracted text directly: {len(response_text)} chars")
                
                # If still no response, log the full event structure for debugging
                if not response_text:
                    logger.error(f"[FINAL RESPONSE] ⚠️ No response text extracted from final event!")
                    logger.error(f"[FINAL RESPONSE] Event type: {type(event)}")
                    logger.error(f"[FINAL RESPONSE] Event repr: {repr(event)[:500]}")
                    # Try to get any string representation
                    try:
                        event_str = str(event)
                        logger.error(f"[FINAL RESPONSE] Event string representation: {event_str[:500]}")
                    except:
                        pass
                    
                    # Check if event has any other attributes that might contain response
                    if hasattr(event, '__dict__'):
                        logger.error(f"[FINAL RESPONSE] Event __dict__ keys: {list(event.__dict__.keys())}")
            except Exception as event_error:
                logger.error(f"[EVENT #{events_received}] Error processing event: {event_error}", exc_info=True)
                # Continue processing other events even if one fails
        
        # Log response summary
        logger.info("-" * 40)
        logger.info(f"[RESPONSE] Events received: {events_received}")
        logger.info(f"[RESPONSE] Tools called: {tool_calls_made}")
        logger.info(f"[RESPONSE] Response length: {len(response_text)} chars")
        logger.info(f"[RESPONSE] Full response: {response_text}")
        
        # Check for empty response - this indicates a problem
        if not response_text or len(response_text.strip()) == 0:
            logger.error("=" * 60)
            logger.error("[ERROR] Empty response received from agent!")
            logger.error(f"[ERROR] Query: {request.query}")
            logger.error(f"[ERROR] Events received: {events_received}")
            logger.error(f"[ERROR] Tools called: {len(tool_calls_made)}")
            logger.error("=" * 60)
            
            # Provide a helpful fallback message
            response_text = (
                "I apologize, but I didn't receive a response from the AI model. "
                "This might be due to a temporary issue. Please try again, or rephrase your question. "
                "If the problem persists, there may be an issue with the agent configuration."
            )
            logger.warning(f"[FALLBACK] Using fallback response message")
        
        # 4. Background Tasks (Memory Consolidation)
        if _memory_service:
            logger.info(f"[MEMORY] Scheduling background memory save for session: {session_id}")
            background_tasks.add_task(save_memory_background, session_id, user_id)

    except Exception as e:
        error_str = str(e)
        logger.error(f"[EXECUTION ERROR] {error_str}", exc_info=True)
        
        # Handle specific error types with user-friendly messages
        if "503" in error_str or "overloaded" in error_str.lower() or "UNAVAILABLE" in error_str:
            logger.warning("[EXECUTION] Model overloaded - returning 503")
            raise HTTPException(
                status_code=503, 
                detail="The AI model is temporarily overloaded. Please try again in a few seconds."
            )
        elif "429" in error_str or "rate limit" in error_str.lower() or "quota" in error_str.lower():
            logger.warning("[EXECUTION] Rate limit hit - returning 429")
            raise HTTPException(
                status_code=429, 
                detail="Rate limit exceeded. Please wait a moment before trying again."
            )
        else:
            raise HTTPException(status_code=500, detail=str(e))

    # 5. Format response as proper Markdown
    formatted_response = await format_response_as_markdown(response_text)
    
    logger.info(f"[COMPLETE] Returning response to client, session_id: {session_id}")
    logger.info("=" * 60)
    return ChatResponse(response=formatted_response, session_id=session_id)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)