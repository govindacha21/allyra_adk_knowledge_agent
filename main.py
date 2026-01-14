"""
Knowledge Agent - FastAPI Application

Production entry point for the Allyra Knowledge Agent.
Integrates Google ADK Runners, Session Management, and Memory Services.
"""

import logging
import os
import re
import uuid
import base64
from contextlib import asynccontextmanager
from typing import Optional, List

from fastapi import FastAPI, HTTPException, BackgroundTasks, UploadFile, File, Form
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
logger = logging.getLogger("KnowledgeAgent")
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

# --- Configuration Constants ---
GOOGLE_CLOUD_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT")
VERTEX_AI_LOCATION = os.getenv("VERTEX_AI_LOCATION", "us-central1")
VERTEX_AI_AGENT_ENGINE_ID = os.getenv("VERTEX_AI_AGENT_ENGINE_ID")

# App name must be Vertex AI compatible: lowercase, letters, numbers, hyphens only
APP_NAME = "allyra-knowledge-agent"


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
    print("🚀 Initializing Knowledge Agent Infrastructure...")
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
    print("✅ Knowledge Agent Ready!")
    print("=" * 60)
    print("")

    yield

    logger.info("🛑 Shutting down services...")
    _session_service = None
    _memory_service = None

# --- FastAPI App Setup ---

app = FastAPI(
    title="Allyra Knowledge Agent",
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
    session_id: Optional[str] = None

class ChatResponse(BaseModel):
    response: str
    session_id: str

class ProviderRequest(BaseModel):
    provider: str
    domain: str
    organization_id: str

class ProviderResponse(BaseModel):
    success: bool
    provider: str
    domain: str
    organization_id: str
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


def get_runner_for_request(user_id: str) -> Runner:
    """
    Creates a Runner specifically for this user.
    Uses get_agent_for_user (dynamic) and injects the global Memory Service.
    """
    # 1. Get the Agent configured with this User's Tools (Composio + RAG)
    agent = get_agent_for_user(user_id)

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
        "agent": "Knowledge Agent",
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
    Useful after updating system prompts.
    """
    clear_agent_cache()
    print("[Cache] ✅ Agent cache cleared - new agents will use updated prompts")
    return {"status": "success", "message": "Agent cache cleared"}

@app.post("/api/provider", response_model=ProviderResponse)
async def provider_endpoint(request: ProviderRequest):
    """
    Provider Configuration Endpoint.
    """
    logger.info(f"[Provider] Provider: {request.provider} | Domain: {request.domain} | Org: {request.organization_id}")
    
    return ProviderResponse(
        success=True,
        provider=request.provider,
        domain=request.domain,
        organization_id=request.organization_id,
        message=f"Provider '{request.provider}' configured for organization '{request.organization_id}'"
    )

@app.post("/api/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest, background_tasks: BackgroundTasks):
    """
    Main Chat Endpoint.
    Handles RAG, Tool Execution, and Memory via the ADK Runner.
    """
    user_id = sanitize_vertex_id(request.user_id)
    
    # Log incoming request details
    logger.info("=" * 60)
    logger.info("[REQUEST] Incoming chat request")
    logger.info(f"[REQUEST] user_id: {request.user_id} -> sanitized: {user_id}")
    logger.info(f"[REQUEST] session_id: {request.session_id}")
    logger.info(f"[REQUEST] query length: {len(request.query)} chars")
    logger.info(f"[REQUEST] query: {request.query}")
    
    # For VertexAiSessionService, we can't provide our own session_id
    # Vertex AI generates them automatically
    session_id = request.session_id.strip() if request.session_id and request.session_id.strip() else None
    
    # Truncate query for logging
    query_preview = request.query[:50] + "..." if len(request.query) > 50 else request.query
    
    # 1. Initialize Runner
    try:
        logger.info(f"[RUNNER] Initializing runner for user: {user_id}")
        runner = get_runner_for_request(user_id)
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
            events_received += 1
            logger.info(f"[EVENT #{events_received}] Type: {type(event).__name__}, is_final: {event.is_final_response()}")
            
            # Log tool calls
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
            
            # Capture final response
            if event.is_final_response() and event.content:
                logger.info(f"[FINAL RESPONSE] Capturing final response")
                for part in event.content.parts:
                    if hasattr(part, 'text') and part.text:
                        response_text += part.text
        
        # Log response summary
        logger.info("-" * 40)
        logger.info(f"[RESPONSE] Events received: {events_received}")
        logger.info(f"[RESPONSE] Tools called: {tool_calls_made}")
        logger.info(f"[RESPONSE] Response length: {len(response_text)} chars")
        logger.info(f"[RESPONSE] Full response: {response_text}")
        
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


@app.post("/api/upload")
async def upload_endpoint(
    files: List[UploadFile] = File(...),
    user_id: str = Form(...),
    query: str = Form(default="Analyze these files."),
    session_id: Optional[str] = Form(default=None),
    background_tasks: BackgroundTasks = BackgroundTasks()
):
    """
    Direct File Analysis Endpoint.
    """
    user_id = sanitize_vertex_id(user_id)
    session_id = sanitize_vertex_id(session_id) if session_id else generate_vertex_session_id()
    runner = get_runner_for_request(user_id)

    # Prepare Multi-modal Input
    parts = [types.Part(text=query)]
    
    for file in files:
        content = await file.read()
        logger.info(f"[Upload] File: {file.filename} ({len(content)} bytes)")
        
        parts.append(types.Part(
            inline_data=types.Blob(
                mime_type=file.content_type or "application/pdf",
                data=base64.b64encode(content).decode('utf-8')
            )
        ))

    response_text = ""
    try:
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=types.Content(role="user", parts=parts)
        ):
            if event.is_final_response() and event.content:
                for part in event.content.parts:
                    if part.text:
                        response_text += part.text

        if _memory_service:
            background_tasks.add_task(save_memory_background, session_id, user_id)

    except Exception as e:
        logger.error(f"Upload Error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

    # Format response as proper Markdown
    formatted_response = await format_response_as_markdown(response_text)

    return {
        "response": formatted_response,
        "session_id": session_id,
        "files_processed": len(files)
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)