"""Indexing Service — Pipeline orchestration (parsing → extracting → indexing)."""
from __future__ import annotations

import io
import json
import os
import threading
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import requests as http_requests
from dotenv import load_dotenv

from storage import file_store as fs
from services.document_service import update_doc_status

load_dotenv(Path(__file__).parent.parent / ".env", override=True)

MINERU_API_TOKEN = os.getenv("MINERU_API_TOKEN", "")
MINERU_API_BASE = "https://mineru.net/api/v4"

import logging

logger = logging.getLogger("indexing_service")

_active_threads: dict[str, threading.Thread] = {}
_cancel_flags: dict[str, bool] = {}


def start_indexing(doc_id: str) -> dict:
    doc = fs.get_doc(doc_id)
    if not doc:
        return None  # type: ignore

    job_id = f"job_{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).isoformat()

    meta = {
        "job_id": job_id,
        "doc_id": doc_id,
        "status": "submitted",
        "stage": "Job submitted",
        "progress": {"parsed_pages": 0, "total_pages": 0, "extracted_entities": 0},
        "created_at": now,
        "elapsed_seconds": 0.0,
        "error": None,
        "pdf_name": doc["filename"],
        "pdf_path": str(fs.UPLOADS_DIR / doc.get("upload_filename", "")),
    }
    fs.save_job_meta(job_id, meta)

    _cancel_flags[job_id] = False
    thread = threading.Thread(target=_run_pipeline, args=(job_id,), daemon=True)
    _active_threads[job_id] = thread
    thread.start()

    return meta


def _update_meta(job_id: str, **kwargs) -> None:
    meta = fs.load_job_meta(job_id) or {}
    meta.update(kwargs)
    meta["elapsed_seconds"] = round(
        (datetime.now(timezone.utc) - datetime.fromisoformat(meta["created_at"])).total_seconds(), 1
    )
    fs.save_job_meta(job_id, meta)


def _mineru_apply_upload_url(filename: str, data_id: str = "") -> tuple[str, str]:
    file_info: dict[str, str] = {"name": filename}
    if data_id:
        file_info["data_id"] = data_id
    resp = http_requests.post(
        f"{MINERU_API_BASE}/file-urls/batch",
        headers={
            "Authorization": f"Bearer {MINERU_API_TOKEN}",
            "Content-Type": "application/json",
        },
        json={"files": [file_info], "model_version": "vlm"},
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"MinerU apply upload URL failed: {data.get('msg', 'unknown error')}")
    batch_id = data["data"]["batch_id"]
    file_url = data["data"]["file_urls"][0]
    return batch_id, file_url


def _mineru_upload_file(upload_url: str, file_path: Path) -> None:
    with open(file_path, "rb") as f:
        put_resp = http_requests.put(
            upload_url,
            data=f,
            timeout=300,
        )
    put_resp.raise_for_status()


def _mineru_submit_task(file_url: str, filename: str) -> str:
    resp = http_requests.post(
        f"{MINERU_API_BASE}/extract/task",
        headers={
            "Authorization": f"Bearer {MINERU_API_TOKEN}",
            "Content-Type": "application/json",
        },
        json={
            "url": file_url,
            "model_version": "vlm",
            "data_id": filename,
        },
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"MinerU submit task failed: {data.get('msg', 'unknown error')}")
    task_id = data["data"]["task_id"]
    if not task_id:
        raise RuntimeError(f"MinerU submit task returned no task_id: {json.dumps(data, ensure_ascii=False)[:500]}")
    return task_id


def _mineru_poll_batch(batch_id: str, job_id: str) -> dict:
    headers = {
        "Authorization": f"Bearer {MINERU_API_TOKEN}",
        "Content-Type": "application/json",
    }
    max_wait = 600
    interval = 5
    elapsed = 0

    while elapsed < max_wait:
        if _cancel_flags.get(job_id):
            raise RuntimeError("Cancelled by user")

        resp = http_requests.get(
            f"{MINERU_API_BASE}/extract-results/batch/{batch_id}",
            headers=headers,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()

        if data.get("code") != 0:
            err_code = data.get("code")
            err_msg = data.get("msg", "unknown error")
            logger.warning("[job=%s] Poll batch_id=%s code=%s msg=%s", job_id, batch_id, err_code, err_msg)
            if elapsed < 60:
                logger.info("[job=%s] Batch not ready yet, retrying... elapsed=%ds", job_id, elapsed)
                time.sleep(interval)
                elapsed += interval
                continue
            raise RuntimeError(f"MinerU poll batch error [{err_code}]: {err_msg}")

        result_data = data.get("data", {})
        extract_result = result_data.get("extract_result", []) if isinstance(result_data, dict) else []

        if not extract_result:
            logger.info("[job=%s] Poll batch_id=%s no results yet, elapsed=%ds", job_id, batch_id, elapsed)
            time.sleep(interval)
            elapsed += interval
            continue

        result = extract_result[0] if isinstance(extract_result, list) else extract_result
        state = result.get("state", "") if isinstance(result, dict) else ""
        logger.info("[job=%s] Poll batch_id=%s state=%s elapsed=%ds", job_id, batch_id, state, elapsed)

        if state == "done":
            return result
        elif state == "failed":
            err_msg = result.get("err_msg", "") if isinstance(result, dict) else ""
            raise RuntimeError(f"MinerU task failed: {err_msg or json.dumps(data, ensure_ascii=False)[:500]}")

        time.sleep(interval)
        elapsed += interval

    raise RuntimeError(f"MinerU task timed out after {max_wait}s")


def _mineru_download_content_list(zip_url: str, output_dir: Path) -> Path:
    resp = http_requests.get(zip_url, timeout=120, stream=True)
    resp.raise_for_status()
    zip_bytes = resp.content

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        zf.extractall(str(output_dir))

    matches = list(output_dir.rglob("*content_list.json"))
    if not matches:
        raise FileNotFoundError(f"No content_list.json found in MinerU output")

    return matches[0]


def _run_pipeline(job_id: str) -> None:
    meta = fs.load_job_meta(job_id)
    if not meta:
        return

    doc_id = meta["doc_id"]
    pdf_path = Path(meta["pdf_path"])
    job_dir = fs.job_dir(job_id)
    start_time = time.time()

    try:
        if _cancel_flags.get(job_id):
            _update_meta(job_id, status="cancelled", stage="Cancelled")
            return

        if not MINERU_API_TOKEN:
            raise RuntimeError("MINERU_API_TOKEN not configured in backend/.env")

        _update_meta(job_id, status="parsing", stage="Uploading document to MinerU Cloud API...")
        mineru_out_dir = job_dir / "mineru_output"
        mineru_out_dir.mkdir(parents=True, exist_ok=True)

        logger.info("[job=%s] Step 1: Applying upload URL for %s", job_id, pdf_path.name)
        batch_id, upload_url = _mineru_apply_upload_url(pdf_path.name)
        logger.info("[job=%s] Step 1 done: batch_id=%s", job_id, batch_id)
        _update_meta(job_id, stage="Uploading file to MinerU Cloud...")

        logger.info("[job=%s] Step 2: Uploading file to MinerU Cloud...", job_id)
        _mineru_upload_file(upload_url, pdf_path)
        logger.info("[job=%s] Step 2 done: file uploaded", job_id)
        _update_meta(job_id, stage="MinerU parsing document (cloud)...")

        logger.info("[job=%s] Step 3: Polling MinerU batch %s...", job_id, batch_id)
        result_data = _mineru_poll_batch(batch_id, job_id)
        logger.info("[job=%s] Step 3 done: result=%s", job_id, json.dumps(result_data, ensure_ascii=False)[:300])

        zip_url = result_data.get("full_zip_url")
        if not zip_url:
            raise RuntimeError(f"MinerU completed but no download URL found: {json.dumps(result_data, ensure_ascii=False)[:500]}")

        _update_meta(job_id, stage="Downloading MinerU results...")
        content_list_path = _mineru_download_content_list(zip_url, mineru_out_dir)

        if _cancel_flags.get(job_id):
            _update_meta(job_id, status="cancelled", stage="Cancelled")
            return

        from pipeline.text_assembler import load_content_list, assemble_pages, count_blocks_by_type
        from pipeline.entity_extractor import create_model, extract_entities
        from pipeline.kg_builder import build_kg, extractions_to_records

        content_list = load_content_list(content_list_path)
        pages = assemble_pages(content_list)
        total_pages = len(pages)
        block_types = count_blocks_by_type(content_list)

        _update_meta(
            job_id,
            status="extracting",
            stage="Extracting entities (LangExtract + DeepSeek)...",
            progress={"parsed_pages": total_pages, "total_pages": total_pages, "extracted_entities": 0},
        )
        update_doc_status(doc_id, "indexing", pages=total_pages)

        model = create_model()
        annotated_docs = []
        total_entities = 0

        for i, page in enumerate(pages):
            if _cancel_flags.get(job_id):
                _update_meta(job_id, status="cancelled", stage="Cancelled")
                return

            _update_meta(
                job_id,
                stage=f"Extracting entities page {i+1}/{total_pages} (LangExtract + DeepSeek)...",
                progress={"parsed_pages": total_pages, "total_pages": total_pages,
                          "extracted_entities": total_entities},
            )
            ann_doc = extract_entities(page.text, model)
            annotated_docs.append(ann_doc)
            total_entities += len(ann_doc.extractions) if ann_doc.extractions else 0

        records = extractions_to_records(pages, annotated_docs, doc_id)
        fs.write_json(job_dir / "extractions.json", records)

        _update_meta(job_id, status="indexing", stage="Building knowledge graph...")

        nodes, edges = build_kg(pages, annotated_docs, doc_id)
        fs.write_json(job_dir / "kg_nodes.json", nodes)
        fs.write_json(job_dir / "kg_edges.json", edges)

        fs.merge_kg(nodes, edges, doc_id)

        alignment_counts: dict[str, int] = {}
        type_counts: dict[str, int] = {}
        for r in records:
            al = r.get("alignment") or "null"
            alignment_counts[al] = alignment_counts.get(al, 0) + 1
            t = r.get("type", "UNKNOWN")
            type_counts[t] = type_counts.get(t, 0) + 1

        elapsed = round(time.time() - start_time, 1)
        stats = {
            "blocks": len(content_list),
            "block_types": block_types,
            "pages": total_pages,
            "raw_extractions": len(records),
            "nodes": len(nodes),
            "edges": len(edges),
            "type_counts": type_counts,
            "alignment_counts": alignment_counts,
            "elapsed_seconds": elapsed,
        }
        fs.write_json(job_dir / "stats.json", stats)

        _update_meta(
            job_id,
            status="done",
            stage="Complete",
            progress={"parsed_pages": total_pages, "total_pages": total_pages,
                      "extracted_entities": len(records)},
        )
        update_doc_status(doc_id, "indexed", pages=total_pages)

    except Exception as exc:
        import traceback
        logger.error("[job=%s] Pipeline FAILED: %s\n%s", job_id, exc, traceback.format_exc())
        _update_meta(job_id, status="failed", stage=f"Error: {exc}", error=str(exc))
        update_doc_status(doc_id, "failed")
    finally:
        _active_threads.pop(job_id, None)
        _cancel_flags.pop(job_id, None)


def get_job_status(job_id: str) -> dict | None:
    return fs.load_job_meta(job_id)


def get_job_result(job_id: str) -> dict | None:
    meta = fs.load_job_meta(job_id)
    if not meta:
        return None
    if meta["status"] != "done":
        return meta

    job_dir = fs.job_dir(job_id)
    stats = fs.read_json(job_dir / "stats.json") or {}
    extractions = fs.read_json(job_dir / "extractions.json") or []
    nodes = fs.read_json(job_dir / "kg_nodes.json") or []
    edges = fs.read_json(job_dir / "kg_edges.json") or []

    return {
        "job_id": meta["job_id"],
        "doc_id": meta["doc_id"],
        "status": "done",
        "stats": stats,
        "extractions": extractions,
        "nodes": nodes,
        "edges": edges,
    }


def cancel_job(job_id: str) -> tuple[bool, str]:
    meta = fs.load_job_meta(job_id)
    if not meta:
        return False, "not_found"
    prev_status = meta["status"]
    _cancel_flags[job_id] = True
    _update_meta(job_id, status="cancelled", stage="Cancelled by user")
    return True, prev_status


def count_active_jobs() -> int:
    return sum(1 for t in _active_threads.values() if t.is_alive())
