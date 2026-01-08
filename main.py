"""
Knowledge Agent - FastAPI Application

Production entry point for the Allyra Knowledge Agent.
Integrates Google ADK Runners, Session Management, and Memory Services.
"""

import logging
import os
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
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService, VertexAiSessionService, DatabaseSessionService
from google.adk.memory import VertexAiRagMemoryService
from google.adk.tools.preload_memory_tool import PreloadMemoryTool
from google.genai import types

# Project Imports
from agent.agent import get_agent_for_user
from config.config import DATABASE_URL, GEMINI_API_KEY

# Configure Logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger("KnowledgeAgent")

# Load Env
load_dotenv()

# Global Services (Initialized in lifespan)
_session_service = None
_memory_service = None

# --- Configuration Constants ---
# Set these in your .env for Production features
GOOGLE_CLOUD_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT")
VERTEX_AI_LOCATION = os.getenv("VERTEX_AI_LOCATION", "us-central1")
VERTEX_AI_AGENT_ENGINE_ID = os.getenv("VERTEX_AI_AGENT_ENGINE_ID") # For Memory Bank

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

    logger.info("🚀 Initializing Knowledge Agent Infrastructure...")

    # 1. Initialize Session Service (Where chat history is stored)
    if GOOGLE_CLOUD_PROJECT and VERTEX_AI_AGENT_ENGINE_ID:
        try:
            logger.info(f"✅ Using Vertex AI Session Storage (Project: {GOOGLE_CLOUD_PROJECT})")
            _session_service = VertexAiSessionService(
                project=GOOGLE_CLOUD_PROJECT,
                location=VERTEX_AI_LOCATION,
                agent_engine_id=VERTEX_AI_AGENT_ENGINE_ID
            )
            
            # Initialize Memory Bank (Long-term Fact Recall)
            logger.info(f"✅ Using Vertex AI Memory Bank")
            _memory_service = VertexAiRagMemoryService(
                project=GOOGLE_CLOUD_PROJECT,
                location=VERTEX_AI_LOCATION,
                agent_engine_id=VERTEX_AI_AGENT_ENGINE_ID
            )
        except Exception as e:
            logger.error(f"❌ Failed to initialize Vertex AI services: {e}")

    # Fallback to Database
    if not _session_service and DATABASE_URL:
        try:
            # Handle async vs sync URL difference if needed, usually ADK handles this
            logger.info(f"✅ Using Database Session Storage")
            _session_service = DatabaseSessionService(db_url=DATABASE_URL)
        except Exception as e:
            logger.error(f"❌ Failed to initialize Database Session: {e}")

    # Fallback to In-Memory
    if not _session_service:
        logger.warning("⚠️  No persistent storage configured. Using In-Memory Sessions (Data lost on restart).")
        _session_service = InMemorySessionService()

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
    allow_origins=["*"], # TODO: Restrict in Production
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

# --- Helper Functions ---

def get_runner_for_request(user_id: str) -> Runner:
    """
    Creates a Runner specifically for this user.
    Unlike the reference which had 1 global agent, we have dynamic agents
    because of the per-user Composio connections.
    """
    # 1. Get the Agent configured with this User's Tools (Composio + RAG)
    agent = get_agent_for_user(user_id)

    # 2. Inject Memory Tool if available (and not already present)
    # This allows the agent to "remember" facts from previous sessions stored in Vertex
    if _memory_service:
        has_memory = any(isinstance(t, PreloadMemoryTool) for t in agent.tools)
        if not has_memory:
            memory_tool = PreloadMemoryTool(memory_service=_memory_service)
            agent.tools.append(memory_tool)

    # 3. Return the Runner
    return Runner(
        agent=agent,
        app_name="allyra_knowledge_agent",
        session_service=_session_service,
        memory_service=_memory_service # Pass this so the runner can auto-save/load
    )

async def save_memory_background(session_id: str, user_id: str):
    """Background task to consolidate conversation into Long-Term Memory."""
    if _memory_service and _session_service:
        try:
            session = await _session_service.get_session(
                app_name="allyra_knowledge_agent",
                user_id=user_id,
                session_id=session_id
            )
            if session:
                await _memory_service.add_session_to_memory(session)
                logger.info(f"🧠 [Memory] Session {session_id} saved to memory bank.")
        except Exception as e:
            logger.warning(f"Failed to save memory: {e}")

# --- Endpoints ---

@app.get("/")
async def root():
    return {
        "status": "online",
        "agent": "Knowledge Agent",
        "storage": type(_session_service).__name__,
        "memory_enabled": _memory_service is not None
    }

@app.get("/health")
async def health_check():
    return {"status": "healthy"}

@app.post("/api/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest, background_tasks: BackgroundTasks):
    """
    Main Chat Endpoint.
    Handles RAG, Tool Execution, and Memory via the ADK Runner.
    """
    user_id = request.user_id
    session_id = request.session_id or str(uuid.uuid4())
    
    # 1. Initialize Runner
    try:
        runner = get_runner_for_request(user_id)
    except Exception as e:
        logger.error(f"Runner Init Failed: {e}")
        raise HTTPException(status_code=500, detail="Agent initialization failed")

    # 2. Ensure Session Exists (create if new)
    try:
        session = await _session_service.get_session(
            app_name="allyra_knowledge_agent",
            user_id=user_id,
            session_id=session_id
        )
        if not session:
            session = await _session_service.create_session(
                app_name="allyra_knowledge_agent",
                user_id=user_id,
                session_id=session_id
            )
            logger.info(f"[Session] Created new session: {session_id}")
    except Exception as e:
        logger.error(f"Session Error: {e}")
        # Create session if get failed
        try:
            session = await _session_service.create_session(
                app_name="allyra_knowledge_agent",
                user_id=user_id,
                session_id=session_id
            )
            logger.info(f"[Session] Created new session after error: {session_id}")
        except Exception as create_error:
            logger.error(f"Session Create Error: {create_error}")

    # 3. Construct Message
    input_text = request.query

    # 4. Execute Run
    response_text = ""
    try:
        logger.info(f"[Chat] User: {user_id} | Query: {request.query}")
        
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=types.Content(role="user", parts=[types.Part(text=input_text)])
        ):
            # Capture Final Response
            if event.is_final_response() and event.content:
                for part in event.content.parts:
                    if hasattr(part, 'text') and part.text:
                        response_text += part.text
        
        # 5. Background Tasks (Memory Consolidation)
        if _memory_service:
            background_tasks.add_task(save_memory_background, session_id, user_id)

    except Exception as e:
        logger.error(f"Execution Error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

    return ChatResponse(response=response_text, session_id=session_id)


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
    This sends files directly to the Gemini Context Window (not the Vector Store).
    Useful for "Read this specific PDF right now" tasks.
    """
    session_id = session_id or str(uuid.uuid4())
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

    return {
        "response": response_text,
        "session_id": session_id,
        "files_processed": len(files)
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)