import os
from google import genai
from google.genai import types

from config.config import GEMINI_API_KEY

client = genai.Client(api_key=GEMINI_API_KEY)

def setup_knowledge_base():
    # 1. Create the Store
    store = client.file_search_stores.create(
        config=types.CreateFileSearchStoreConfig(
            display_name="Enterprise_Knowledge_Hub"
        )
    )
    print(f"Store Created: {store.name}")
    
    # 2. Upload a test file (e.g., your ARD PDF)
    # This simulates the "Ingestion" phase
    file_path = "ARD_Document.pdf" 
    if os.path.exists(file_path):
        client.file_search_stores.upload_to_file_search_store(
            file=file_path,
            file_search_store_name=store.name,
            config={
                'display_name': 'Agent Requirement Document v1.0',
                # Custom metadata for Permission & Version logic
                'custom_metadata': [
                    {'key': 'access_group', 'string_value': 'public'},
                    {'key': 'version', 'string_value': 'final'}
                ]
            }
        )
        print("File uploaded and indexed.")
    else:
        print("Test file not found, creating empty store.")

    return store.name

if __name__ == "__main__":
    setup_knowledge_base()