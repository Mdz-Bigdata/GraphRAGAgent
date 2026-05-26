"""Test MinerU Cloud API - debug poll response structure."""
import os
import json
import time
import sys
from pathlib import Path

from dotenv import load_dotenv
import requests as http_requests

load_dotenv(Path(__file__).parent / ".env", override=True)

MINERU_API_TOKEN = os.getenv("MINERU_API_TOKEN", "")
MINERU_API_BASE = "https://mineru.net/api/v4"

pdf_path = Path(__file__).parent / "data" / "uploads" / "8ac2f56f_02_SR 教育-第二章.pdf"

print(f"PDF exists: {pdf_path.exists()}")

# Step 1: Apply upload URL
file_info = {"name": pdf_path.name}
resp = http_requests.post(
    f"{MINERU_API_BASE}/file-urls/batch",
    headers={
        "Authorization": f"Bearer {MINERU_API_TOKEN}",
        "Content-Type": "application/json",
    },
    json={"files": [file_info], "model_version": "vlm"},
    timeout=30,
)
data = resp.json()
batch_id = data["data"]["batch_id"]
upload_url = data["data"]["file_urls"][0]
print(f"batch_id: {batch_id}")

# Step 2: Upload file
with open(pdf_path, "rb") as f:
    put_resp = http_requests.put(upload_url, data=f, timeout=300)
print(f"Upload status: {put_resp.status_code}")

# Step 3: Poll task - print FULL response
print("\n=== Polling with full response dump ===")
headers = {"Authorization": f"Bearer {MINERU_API_TOKEN}"}

for i in range(6):
    time.sleep(10)
    resp = http_requests.get(
        f"{MINERU_API_BASE}/extract/task/{batch_id}",
        headers=headers,
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    print(f"\n--- Poll #{i+1} (at {10*(i+1)}s) ---")
    print(f"Full response: {json.dumps(data, ensure_ascii=False, indent=2)[:2000]}")
    
    # Try different state field paths
    state_v1 = data.get("data", {}).get("state", "")
    state_v2 = data.get("data", {}).get("status", "")
    state_v3 = data.get("state", "")
    state_v4 = data.get("status", "")
    print(f"  data.state = '{state_v1}'")
    print(f"  data.status = '{state_v2}'")
    print(f"  root.state = '{state_v3}'")
    print(f"  root.status = '{state_v4}'")
    
    if state_v1 in ("done", "failed") or state_v2 in ("done", "failed"):
        print("Task completed!")
        break
