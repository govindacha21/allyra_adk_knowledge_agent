#!/usr/bin/env python3
"""
Test script for chat upload flow (file_url + provider).
Run with server on port 8002: uvicorn main:app --host 0.0.0.0 --port 8002 --reload
Then: python test_upload_flow.py
"""
import requests

BASE = "http://127.0.0.1:8002"

def main():
    print("1. Health check...")
    r = requests.get(f"{BASE}/health", timeout=5)
    print(f"   {r.status_code} {r.json()}\n")

    print("2. Set provider for test user/org...")
    r = requests.post(
        f"{BASE}/api/provider",
        json={
            "user_id": "test-user-1",
            "organization_id": "test-org-1",
            "provider": ["onedrive", "google drive"],
        },
        timeout=10,
    )
    print(f"   {r.status_code} {r.json()}\n")

    print("3. Chat: query='upload' + file_url (no provider in query)...")
    r = requests.post(
        f"{BASE}/api/chat",
        json={
            "query": "upload",
            "user_id": "test-user-1",
            "organization_id": "test-org-1",
            "file_url": "https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf",
        },
        timeout=30,
    )
    data = r.json()
    print(f"   status: {r.status_code}")
    print(f"   response: {data.get('response', '')[:250]}")
    print(f"   session_id: {data.get('session_id')}\n")
    session_id = data.get("session_id")

    print("4. Follow-up: query='OneDrive', NO file_url, same session_id...")
    r2 = requests.post(
        f"{BASE}/api/chat",
        json={
            "query": "OneDrive",
            "user_id": "test-user-1",
            "organization_id": "test-org-1",
            "session_id": session_id,
        },
        timeout=60,
    )
    data2 = r2.json()
    print(f"   status: {r2.status_code}")
    print(f"   response: {(data2.get('response') or '')[:400]}")
    print(f"   session_id: {data2.get('session_id')}\n")

    print("Done.")


if __name__ == "__main__":
    main()
