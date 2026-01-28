# InfoFinder Agent - Description

## Overview

**InfoFinder** is an intelligent AI assistant built on Google's Agent Development Kit (ADK) that provides seamless access to enterprise knowledge across multiple cloud storage platforms. It combines the power of Gemini AI with Retrieval-Augmented Generation (RAG) to deliver accurate, context-aware responses from your organization's documents.

## Core Capabilities

### 1. Enterprise Knowledge Search (RAG)
- **Intelligent Document Search**: Search across all indexed documents in your personal Knowledge Base using natural language queries
- **Per-User Knowledge Stores**: Each user gets their own isolated Knowledge Store, ensuring data privacy and multi-tenancy
- **Automatic Document Indexing**: Documents from connected cloud storage are automatically indexed for future searches
- **Citation-Backed Responses**: All answers include references to source documents

### 2. Cloud Storage Integration
InfoFinder connects to major enterprise cloud storage platforms via Composio MCP (Model Context Protocol):

| Platform | Capabilities |
|----------|-------------|
| **Google Drive** | Search, browse, upload, download, share files |
| **Microsoft OneDrive** | Search, browse, upload, download, manage files |
| **Microsoft SharePoint** | Search across sites, list libraries, access documents |

### 3. Direct File Upload to Cloud
- Upload files directly to your connected cloud storage (Google Drive, OneDrive, or SharePoint)
- Fast, direct API uploads that bypass LLM processing for optimal speed
- Optional automatic indexing to Knowledge Base after upload

### 4. Session & Memory Management
- **Persistent Sessions**: Conversations maintain context using Vertex AI Session Service
- **Long-term Memory**: Memory Bank Service consolidates conversation history for richer interactions
- **Fallback Support**: Graceful degradation to database or in-memory sessions when Vertex AI is unavailable

## How It Works

### Knowledge Base Workflow

When you ask a question about document content:

```
1. Search Knowledge Base First
   ↓ Found? → Return answer with citations ✓
   
2. If Not Found → Search Cloud Storage
   ↓ Found document?
   
3. Get Correct Download URL
   • Google Drive: Use webContentLink
   • OneDrive/SharePoint: Use @microsoft.graph.downloadUrl
   
4. Index Document to Knowledge Base
   ↓
   
5. Search Knowledge Base Again
   ↓
   
6. Return Answer with Citations ✓
```

### Provider Access Control

Organizations can restrict which cloud storage providers users can access:
- Configurable per organization
- Agent only mentions and connects to allowed providers
- Seamless UX - users only see what they're authorized to use

## Technical Architecture

### Components

```
┌─────────────────────────────────────────────────────────────┐
│                     FastAPI Application                      │
├─────────────────────────────────────────────────────────────┤
│                                                              │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐  │
│  │   /api/chat  │    │/api/upload-  │    │   /health    │  │
│  │              │    │  to-cloud    │    │              │  │
│  └──────┬───────┘    └──────┬───────┘    └──────────────┘  │
│         │                   │                               │
│  ┌──────▼───────────────────▼──────┐                       │
│  │         ADK Runner               │                       │
│  │   (Gemini 2.5 Flash Model)       │                       │
│  └──────────────┬───────────────────┘                       │
│                 │                                            │
│  ┌──────────────▼───────────────────┐                       │
│  │         InfoFinder Agent          │                       │
│  │                                   │                       │
│  │  ┌─────────────────────────────┐ │                       │
│  │  │     Composio MCP Toolset    │ │                       │
│  │  │  • Google Drive Tools       │ │                       │
│  │  │  • OneDrive Tools           │ │                       │
│  │  │  • SharePoint Tools         │ │                       │
│  │  └─────────────────────────────┘ │                       │
│  │                                   │                       │
│  │  ┌─────────────────────────────┐ │                       │
│  │  │      RAG Tools (Gemini)     │ │                       │
│  │  │  • search_knowledge_base    │ │                       │
│  │  │  • index_document_to_kb     │ │                       │
│  │  └─────────────────────────────┘ │                       │
│  └───────────────────────────────────┘                       │
│                                                              │
└─────────────────────────────────────────────────────────────┘
                              │
          ┌───────────────────┼───────────────────┐
          ▼                   ▼                   ▼
┌──────────────────┐ ┌──────────────────┐ ┌──────────────────┐
│  Gemini File     │ │ Vertex AI        │ │    Composio      │
│  Search (RAG)    │ │ Session/Memory   │ │    Platform      │
│                  │ │ Services         │ │                  │
│ Per-User         │ │ • Sessions       │ │ • Google Drive   │
│ Knowledge Stores │ │ • Memory Bank    │ │ • OneDrive       │
└──────────────────┘ └──────────────────┘ │ • SharePoint     │
                                          └──────────────────┘
```

### Key Technologies

| Technology | Purpose |
|------------|---------|
| **Google ADK** | Agent framework with Runner, SessionService, MemoryBankService |
| **Gemini 2.5 Flash** | LLM for understanding queries and generating responses |
| **Gemini File Search** | RAG-based document search with per-user Knowledge Stores |
| **Composio MCP** | Model Context Protocol for cloud storage tool integration |
| **FastAPI** | High-performance async web framework |
| **Vertex AI** | Production-grade session and memory services |

## Tool Registry

InfoFinder has access to tools organized by category:

### Cloud Storage Tools (via Composio)
- **Google Drive**: Upload, download, search, list, share, manage permissions
- **OneDrive**: Upload, download, search, list, manage files
- **SharePoint**: Search, list files, access document libraries

### RAG Tools (Native)
- **search_knowledge_base**: Query indexed documents with natural language
- **index_document_to_knowledge_base**: Add documents to user's Knowledge Store

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/chat` | POST | Chat with the agent, ask questions, execute tasks |
| `/api/upload-to-cloud` | POST | Upload files directly to connected cloud storage |
| `/health` | GET | Health check and service status |

## Security & Multi-Tenancy

- **User Isolation**: Each user has their own Knowledge Store and agent instance
- **Organization Controls**: Provider access can be restricted per organization
- **Secure Authentication**: OAuth2 flows for cloud storage connections
- **No Data Mixing**: Documents indexed by one user are never visible to others

## Use Cases

1. **Document Q&A**: "What does the Q3 report say about revenue growth?"
2. **File Discovery**: "Find all PDFs in my SharePoint related to project Alpha"
3. **Cloud Upload**: Upload documents to your preferred cloud storage
4. **Cross-Platform Search**: Search across all connected cloud storage platforms
5. **Knowledge Building**: Automatically index important documents for faster future access

---

*InfoFinder - Bringing enterprise knowledge to your fingertips*
