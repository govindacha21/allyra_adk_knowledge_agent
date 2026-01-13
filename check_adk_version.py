#!/usr/bin/env python3
"""
Diagnostic script to check google-adk version and available memory classes.
Run this on the server to diagnose the import issue.
"""

import sys

print("=" * 60)
print("Google ADK Version Diagnostic")
print("=" * 60)

# Check package version
try:
    import google.adk
    version = getattr(google.adk, '__version__', 'Unknown')
    print(f"✅ google-adk version: {version}")
except ImportError as e:
    print(f"❌ Failed to import google.adk: {e}")
    sys.exit(1)

# Check what's available in google.adk.memory
print("\n" + "=" * 60)
print("Checking google.adk.memory module...")
print("=" * 60)

try:
    import google.adk.memory
    print(f"✅ Module path: {google.adk.memory.__file__}")
    
    # List all attributes
    print("\nAvailable attributes in google.adk.memory:")
    attrs = [attr for attr in dir(google.adk.memory) if not attr.startswith('_')]
    for attr in sorted(attrs):
        obj = getattr(google.adk.memory, attr)
        obj_type = type(obj).__name__
        print(f"  - {attr} ({obj_type})")
    
    # Check for __all__
    if hasattr(google.adk.memory, '__all__'):
        print(f"\n__all__ exports: {google.adk.memory.__all__}")
    
    # Try to import VertexAiMemoryBankService
    print("\n" + "=" * 60)
    print("Testing imports...")
    print("=" * 60)
    
    try:
        from google.adk.memory import VertexAiMemoryBankService
        print("✅ VertexAiMemoryBankService: Available")
    except ImportError as e:
        print(f"❌ VertexAiMemoryBankService: NOT AVAILABLE - {e}")
    
    # Check for alternatives
    alternatives = ['VertexAiRagMemoryService', 'InMemoryMemoryService', 'BaseMemoryService']
    for alt in alternatives:
        try:
            from google.adk.memory import alt
            print(f"✅ {alt}: Available")
        except ImportError:
            print(f"❌ {alt}: Not available")
    
except ImportError as e:
    print(f"❌ Failed to import google.adk.memory: {e}")
    sys.exit(1)

# Check pip show output
print("\n" + "=" * 60)
print("Package Information (run: pip show google-adk)")
print("=" * 60)
print("Run this command on the server to see full package details:")
print("  pip show google-adk")

print("\n" + "=" * 60)
print("Recommended Action:")
print("=" * 60)
print("If VertexAiMemoryBankService is not available, upgrade google-adk:")
print("  pip install --upgrade 'google-adk>=1.10.0'")
print("=" * 60)
