"""
Knowledge Store Management Utilities.

NOTE: This file is now optional. Knowledge Stores are created automatically
on a per-user basis when a user first indexes a document.

Each user has their own isolated Knowledge Store:
- Store name format: user_knowledge_store_{user_id}
- Documents indexed by one user are NOT visible to other users
- Stores are created on-demand, no manual setup required

This script can be used for:
- Testing the store creation manually
- Debugging store-related issues
- Cleaning up old stores
"""

import os
from google import genai
from google.genai import types

# Get API key from environment
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
if not GEMINI_API_KEY:
    print("ERROR: GEMINI_API_KEY is not set")
    exit(1)

client = genai.Client(api_key=GEMINI_API_KEY)


def list_all_stores():
    """List all Knowledge Stores in the account."""
    print("=" * 60)
    print("Listing all Knowledge Stores:")
    print("=" * 60)
    
    stores = client.file_search_stores.list()
    count = 0
    
    for store in stores:
        count += 1
        print(f"\n📦 Store #{count}")
        print(f"   Name: {store.name}")
        print(f"   Display Name: {store.display_name}")
        if hasattr(store, 'create_time'):
            print(f"   Created: {store.create_time}")
    
    if count == 0:
        print("No stores found.")
    else:
        print(f"\n{'=' * 60}")
        print(f"Total stores: {count}")
    
    return count


def create_store_for_user(user_id: str):
    """
    Manually create a Knowledge Store for a specific user.
    
    Note: This is normally done automatically when the user first indexes a document.
    """
    safe_user_id = "".join(c if c.isalnum() or c in "_-" else "_" for c in user_id)
    store_display_name = f"user_knowledge_store_{safe_user_id}"
    
    print(f"Creating store for user: {user_id}")
    print(f"Store display name: {store_display_name}")
    
    try:
        store = client.file_search_stores.create(
            config=types.CreateFileSearchStoreConfig(
                display_name=store_display_name
            )
        )
        print(f"✅ Store created: {store.name}")
        return store.name
    except Exception as e:
        print(f"❌ Failed to create store: {e}")
        return None


def delete_store(store_name: str):
    """
    Delete a Knowledge Store by its full resource name.
    
    WARNING: This will permanently delete all documents in the store!
    """
    print(f"⚠️ Deleting store: {store_name}")
    
    try:
        client.file_search_stores.delete(name=store_name)
        print(f"✅ Store deleted: {store_name}")
        return True
    except Exception as e:
        print(f"❌ Failed to delete store: {e}")
        return False


def upload_test_document(store_name: str, file_path: str, display_name: str = None):
    """
    Upload a test document to a specific store.
    """
    if not os.path.exists(file_path):
        print(f"❌ File not found: {file_path}")
        return False
    
    if display_name is None:
        display_name = os.path.basename(file_path)
    
    print(f"Uploading {display_name} to {store_name}...")
    
    try:
        operation = client.file_search_stores.upload_to_file_search_store(
            file=file_path,
            file_search_store_name=store_name,
            config={
                'display_name': display_name,
                'custom_metadata': [
                    {'key': 'source', 'string_value': 'manual_test'},
                    {'key': 'auto_indexed', 'string_value': 'false'}
                ]
            }
        )
        print(f"✅ Upload started: {operation}")
        return True
    except Exception as e:
        print(f"❌ Failed to upload: {e}")
        return False


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python create_store.py list          - List all stores")
        print("  python create_store.py create <user_id>  - Create store for user")
        print("  python create_store.py delete <store_name> - Delete a store")
        print()
        print("Examples:")
        print("  python create_store.py list")
        print("  python create_store.py create user123")
        print()
        # Default: list stores
        list_all_stores()
    elif sys.argv[1] == "list":
        list_all_stores()
    elif sys.argv[1] == "create" and len(sys.argv) >= 3:
        create_store_for_user(sys.argv[2])
    elif sys.argv[1] == "delete" and len(sys.argv) >= 3:
        confirm = input(f"Are you sure you want to delete {sys.argv[2]}? (yes/no): ")
        if confirm.lower() == "yes":
            delete_store(sys.argv[2])
        else:
            print("Cancelled.")
    else:
        print("Unknown command. Run without arguments for help.")
