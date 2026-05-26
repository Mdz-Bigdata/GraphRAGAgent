"""Test MinerU Cloud API full pipeline: upload → poll → download."""
import os
import json
import time
import sys
import io
import zipfile
from pathlib import Path

from dotenv import load_dotenv
import requests as http_requests

load_dotenv(Path(__file__).parent / ".env", override=True)

MINERU_API_TOKEN = os.getenv("MINERU_API_TOKEN", "")
MINERU_API_BASE = "https://mineru.net/api/v4"

pdf_path = Path(__file__).parent / "data" / "uploads" / "8ac2f56f_02_SR 教育-第二章.pdf"

print(f"MINERU_API_TOKEN: {MINERU_API_TOKEN[:20]}... (len={len(MINERU_API_TOKEN)})")
print(f"PDF exists: {pdf_path.exists()}, size: {pdf_path.stat().st_size if pdf_path.exists() else 0}")

if not pdf_path.exists():
    print("ERROR: PDF file not found!")
    sys.exit(1)

# Step 1: Apply upload URL
print("\n=== Step 1: Apply upload URL ===")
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
print(f"Status: {resp.status_code}")
data = resp.json()
print(f"Response: {json.dumps(data, ensure_ascii=False)[:300]}")

if data.get("code") != 0:
    print("FAILED: Apply upload URL")
    sys.exit(1)

batch_id = data["data"]["batch_id"]
upload_url = data["data"]["file_urls"][0]
print(f"batch_id: {batch_id}")
print(f"upload_url: {upload_url[:80]}...")

# Step 2: Upload file
print("\n=== Step 2: Upload file ===")
with open(pdf_path, "rb") as f:
    put_resp = http_requests.put(upload_url, data=f, timeout=300)
print(f"Upload status: {put_resp.status_code}")
if put_resp.status_code >= 400:
    print(f"Upload FAILED: {put_resp.text[:500]}")
    sys.exit(1)

# Step 3: Poll task
print("\n=== Step 3: Poll task ===")
headers = {"Authorization": f"Bearer {MINERU_API_TOKEN}"}
max_wait = 600
interval = 10
elapsed = 0

while elapsed < max_wait:
    resp = http_requests.get(
        f"{MINERU_API_BASE}/extract/task/{batch_id}",
        headers=headers,
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    state = data.get("data", {}).get("state", "")
    print(f"  [{elapsed}s] state={state}")

    if state == "done":
        result = data["data"]
        print(f"  DONE! Result keys: {list(result.keys())}")
        zip_url = result.get("full_zip_url")
        if not zip_url:
            extract_result = result.get("extract_result", [])
            for item in extract_result if isinstance(extract_result, list) else []:
                if isinstance(item, dict) and item.get("full_zip_url"):
                    zip_url = item["full_zip_url"]
                    break
        if zip_url:
            print(f"  zip_url: {zip_url[:100]}...")
        else:
            print(f"  No zip_url found! Full result: {json.dumps(result, ensure_ascii=False)[:500]}")
        break
    elif state == "failed":
        err_msg = data.get("data", {}).get("err_msg", "")
        print(f"  FAILED: {err_msg}")
        break

    time.sleep(interval)
    elapsed += interval
else:
    print("  TIMEOUT!")

print("\n=== Test complete ===")
