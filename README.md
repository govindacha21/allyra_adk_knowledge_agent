# Allyra ADK Knowledge Agent

A FastAPI-based Knowledge Agent powered by Google ADK (Agent Development Kit).

## Features

- **User-Specific Knowledge Bases**: Each user has their own isolated Knowledge Store
- **Gemini File Search**: Search indexed documents using Gemini's RAG capabilities
- **Auto-Indexing**: Documents from cloud storage can be automatically indexed
- **Cloud Storage Integration**: Connect to Google Drive, OneDrive, SharePoint via Composio
- **Vertex AI Integration**: Session and Memory services for production deployments

## Architecture

### Knowledge Stores (Per-User)

Each user gets their own isolated Knowledge Store:
- Store name format: `user_knowledge_store_{user_id}`
- Documents indexed by one user are NOT visible to other users
- Stores are created on-demand when a user first indexes a document
- No manual setup required

### Tools

1. **search_knowledge_base**: Search the user's personal Knowledge Base
2. **index_document_to_knowledge_base**: Index a document into the user's Knowledge Store

## Environment Variables

Required:
- `GEMINI_API_KEY` - Google Gemini API key
- `COMPOSIO_API_KEY` - Composio API key for cloud storage integration

Optional (for Vertex AI):
- `GOOGLE_CLOUD_PROJECT` - GCP project ID (auto-detected from service account if not set)
- `VERTEX_AI_LOCATION` - Vertex AI location (default: us-central1)
- `VERTEX_AI_AGENT_ENGINE_ID` - Agent Engine ID for session/memory services

## Setup

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Set environment variables:
   ```bash
   export GEMINI_API_KEY="your-api-key"
   export COMPOSIO_API_KEY="your-composio-key"
   ```

3. (Optional) Add `service-account-key.json` for Vertex AI authentication

4. Run the server:
   ```bash
   uvicorn main:app --reload
   ```

## API Endpoints

- `POST /api/chat` - Chat with the agent
- `POST /api/upload` - Upload documents
- `GET /health` - Health check

## Managing Knowledge Stores

Use `create_store.py` for manual store management:

```bash
# List all stores
python create_store.py list

# Create store for a user (normally automatic)
python create_store.py create user123

# Delete a store
python create_store.py delete <store_name>
```
