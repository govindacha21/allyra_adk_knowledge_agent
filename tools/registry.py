"""
Tool registry for managing available toolkits.
"""

from typing import Dict, List, Optional
from .models import Toolkit


class ToolRegistry:
    """Centralized registry for managing toolkits."""
    
    _instance: Optional['ToolRegistry'] = None
    _toolkits: Dict[str, Toolkit] = {}
    _toolkits_by_id: Dict[str, Toolkit] = {}
    
    def __new__(cls):
        """Singleton pattern implementation."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialize()
        return cls._instance
    
    def _initialize(self) -> None:
        """Initialize the registry with default toolkits."""
        default_toolkits = [
            
            Toolkit(
                tool_id="1e124d4e-bff8-4f41-96fe-9a8ecc96019a",
                tool_name="Google Drive",
                toolkit="googledrive",
                description=(
                    "Google Drive toolkit enables file and folder management in Google Drive. "
                    "You can create, upload, download, and delete files and folders, search for "
                    "files, manage file sharing permissions, organize files with labels, create "
                    "shortcuts, manage comments and replies, work with shared drives, and perform "
                    "bulk file operations. Use this toolkit for all file storage and management "
                    "tasks in Google Drive."
                )
            ),

            Toolkit(
                tool_id="b4e6d8f0-3c5e-7a9b-0d2f-4a6c8e0f2a4b",
                tool_name="SharePoint",
                toolkit="SHARE_POINT",
                description=(
                    "SharePoint toolkit enables document and site management in Microsoft SharePoint. "
                    "You can upload, download, and manage files and folders, create and manage sites "
                    "and lists, manage document libraries, handle permissions and sharing, search for "
                    "content, manage metadata, work with versions, create and manage pages, and perform "
                    "bulk operations on SharePoint resources. Use this toolkit for all SharePoint-related "
                    "tasks including document management, collaboration, and site administration."
                )
            ),
            
            Toolkit(
                tool_id="7bbc22f1-b69a-42c4-828f-d80f9a05a00c",
                tool_name="OneDrive",
                toolkit="ONE_DRIVE",
                description=(
                    "OneDrive toolkit provides comprehensive cloud storage and file management capabilities integrated "
                    "with Microsoft 365. You can upload, download, and manage files and folders, create and organize "
                    "directories, share files and folders with permissions, search for files, manage file versions, handle "
                    "file metadata, move and copy files, delete files and folders, manage file sharing links, and perform "
                    "bulk file operations. Use this toolkit for all cloud storage tasks including file management, file "
                    "sharing, folder organization, and document storage with Microsoft OneDrive."
                )
            ),
            
            Toolkit(
                tool_id="rag-knowledge-base-v1", # Generate a static UUID if you prefer
                tool_name="Enterprise Knowledge Search",
                toolkit="GEMINI_FILE_SEARCH",
                description=(
                    "The Knowledge Search engine allows you to read, summarize, and extract "
                    "answers from the company's indexed documents (PDFs, Policies, Contracts). "
                    "It automatically handles version checking (prioritizing 'Final' over 'Draft') "
                    "and provides strict citations. Use this tool whenever the user asks for "
                    "information that might be stored in a file."
                )
            ),
        ]
        
        for toolkit in default_toolkits:
            self._register(toolkit)
    
    def _register(self, toolkit: Toolkit) -> None:
        """Register a toolkit in the registry."""
        if toolkit.tool_id in self._toolkits_by_id:
            raise ValueError(f"Toolkit with ID '{toolkit.tool_id}' already registered")
        self._toolkits[toolkit.toolkit] = toolkit
        self._toolkits_by_id[toolkit.tool_id] = toolkit


# Global registry instance
_registry = ToolRegistry()


# Public API functions
def get_toolkit_by_id(tool_id: str) -> Optional[Toolkit]:
    """Get a toolkit by its UUID."""
    return _registry._toolkits_by_id.get(tool_id)


def get_all_toolkits() -> List[str]:
    """Get all toolkit slugs."""
    return list(_registry._toolkits.keys())


def get_all_toolkit_objects() -> List[dict]:
    """Get all toolkit objects as dictionaries."""
    return [toolkit.model_dump() for toolkit in _registry._toolkits.values()]
