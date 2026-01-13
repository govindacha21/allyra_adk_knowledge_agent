import asyncio
import json
import os

from dotenv import load_dotenv

# Load environment variables from the project .env
load_dotenv()

# Note: Knowledge Stores are now user-specific (per user_id)
# Each user gets their own isolated Knowledge Store created on-demand
# No global GEMINI_KNOWLEDGE_STORE_ID is needed anymore

COMPOSIO_API_KEY = os.getenv("COMPOSIO_API_KEY")
if not COMPOSIO_API_KEY:
    raise ValueError("COMPOSIO_API_KEY is not set")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
if not GEMINI_API_KEY:
    raise ValueError("GEMINI_API_KEY is not set")

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./sessions.db")
if not DATABASE_URL:
    raise ValueError("DATABASE_URL is not set")

# Composio cache directory - use a writable location within the project
COMPOSIO_CACHE_DIR = os.getenv("COMPOSIO_CACHE_DIR", os.path.join(os.getcwd(), ".composio_cache"))
# Ensure the cache directory exists
os.makedirs(COMPOSIO_CACHE_DIR, exist_ok=True)
# Set the environment variable for Composio to use
os.environ["COMPOSIO_CACHE_DIR"] = COMPOSIO_CACHE_DIR

