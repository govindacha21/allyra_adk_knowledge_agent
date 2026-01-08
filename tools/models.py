"""
Tool and toolkit data models.

This module defines the data structures for tools and toolkits using Pydantic
for validation and type safety.
"""

from typing import Optional
from pydantic import BaseModel, Field


class Toolkit(BaseModel):
    """
    Represents a toolkit configuration.
    
    A toolkit is a collection of tools that work together to provide
    functionality for a specific service or platform.
    """
    tool_id: str = Field(..., description="Unique identifier for the toolkit (UUID)")
    tool_name: str = Field(..., description="Human-readable name of the toolkit")
    toolkit: str = Field(..., description="Toolkit slug/identifier (e.g., 'gmail', 'googledrive')")
    description: str = Field(..., description="Detailed description of toolkit capabilities")
    
    class Config:
        """Pydantic model configuration."""
        frozen = True  # Immutable after creation
        json_schema_extra = {
            "example": {
                "tool_id": "5a14632d-9583-46ad-aca9-ef9a8c95b9fd",
                "tool_name": "Gmail",
                "toolkit": "gmail",
                "description": "Gmail toolkit provides comprehensive email management capabilities."
            }
        }

