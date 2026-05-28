"""
JSON-file database layer for SGBanker.

Directory layout under SGBanker/data/:
  uploads/
    {doc_id}/
      meta.json          ← document metadata
      {filename}         ← raw uploaded file
  reviews/
    {review_id}/
      meta.json          ← review metadata + columns_config + document_ids
      cells.json         ← list of cell objects
      chats/
        {chat_id}.json   ← { meta: {...}, messages: [...] }
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
REVIEWS_DIR = DATA_DIR / "reviews"

UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
REVIEWS_DIR.mkdir(parents=True, exist_ok=True)

# Per-review write locks so background generation threads don't corrupt cells.json
_review_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()


def _review_lock(review_id: str) -> threading.Lock:
    with _locks_lock:
        if review_id not in _review_locks:
            _review_locks[review_id] = threading.Lock()
        return _review_locks[review_id]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    return str(uuid.uuid4())


def _read_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

def create_document(filename: str, file_type: str, file_bytes: bytes) -> dict:
    doc_id = _new_id()
    doc_dir = UPLOADS_DIR / doc_id
    doc_dir.mkdir(parents=True, exist_ok=True)

    file_path = doc_dir / filename
    file_path.write_bytes(file_bytes)

    meta = {
        "id": doc_id,
        "filename": filename,
        "file_type": file_type,
        "file_path": str(file_path),
        "created_at": _now(),
    }
    _write_json(doc_dir / "meta.json", meta)
    return meta


def get_document(doc_id: str) -> dict | None:
    path = UPLOADS_DIR / doc_id / "meta.json"
    if not path.exists():
        return None
    return _read_json(path)


def list_documents() -> list[dict]:
    docs = []
    for doc_dir in sorted(UPLOADS_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        meta_path = doc_dir / "meta.json"
        if meta_path.exists():
            try:
                docs.append(_read_json(meta_path))
            except Exception:
                pass
    return docs


def delete_document(doc_id: str) -> None:
    doc_dir = UPLOADS_DIR / doc_id
    if doc_dir.exists():
        import shutil
        shutil.rmtree(doc_dir)


# ---------------------------------------------------------------------------
# Reviews
# ---------------------------------------------------------------------------

def create_review(
    title: str,
    document_ids: list[str],
    columns_config: list[dict],
    workflow_id: str | None = None,
) -> dict:
    review_id = _new_id()
    review_dir = REVIEWS_DIR / review_id
    review_dir.mkdir(parents=True, exist_ok=True)

    meta = {
        "id": review_id,
        "title": title,
        "columns_config": columns_config,
        "document_ids": document_ids,
        "workflow_id": workflow_id,
        "created_at": _now(),
        "updated_at": _now(),
    }
    _write_json(review_dir / "meta.json", meta)

    # Seed cells
    cells: list[dict] = []
    for doc_id in document_ids:
        for col in columns_config:
            cells.append(_make_cell(review_id, doc_id, col["index"]))
    _write_json(review_dir / "cells.json", cells)

    return meta


def get_review(review_id: str) -> dict | None:
    path = REVIEWS_DIR / review_id / "meta.json"
    if not path.exists():
        return None
    return _read_json(path)


def list_reviews() -> list[dict]:
    reviews = []
    for review_dir in sorted(REVIEWS_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        meta_path = review_dir / "meta.json"
        if meta_path.exists():
            try:
                meta = _read_json(meta_path)
                # Attach document count
                cells_path = review_dir / "cells.json"
                if cells_path.exists():
                    cells = _read_json(cells_path)
                    meta["document_count"] = len({c["document_id"] for c in cells})
                else:
                    meta["document_count"] = len(meta.get("document_ids") or [])
                reviews.append(meta)
            except Exception:
                pass
    return reviews


def update_review(review_id: str, **fields) -> dict | None:
    meta = get_review(review_id)
    if meta is None:
        return None
    meta.update(fields)
    meta["updated_at"] = _now()
    _write_json(REVIEWS_DIR / review_id / "meta.json", meta)
    return meta


def delete_review(review_id: str) -> None:
    review_dir = REVIEWS_DIR / review_id
    if review_dir.exists():
        import shutil
        shutil.rmtree(review_dir)


# ---------------------------------------------------------------------------
# Cells
# ---------------------------------------------------------------------------

def _make_cell(review_id: str, document_id: str, column_index: int) -> dict:
    return {
        "id": _new_id(),
        "review_id": review_id,
        "document_id": document_id,
        "column_index": column_index,
        "status": "pending",
        "content": None,
        "created_at": _now(),
        "updated_at": _now(),
    }


def get_cells(review_id: str) -> list[dict]:
    path = REVIEWS_DIR / review_id / "cells.json"
    if not path.exists():
        return []
    return _read_json(path)


def upsert_cell(
    review_id: str,
    document_id: str,
    column_index: int,
    status: str,
    content: dict | None = None,
) -> dict:
    lock = _review_lock(review_id)
    with lock:
        path = REVIEWS_DIR / review_id / "cells.json"
        cells: list[dict] = _read_json(path) if path.exists() else []
        for cell in cells:
            if cell["document_id"] == document_id and cell["column_index"] == column_index:
                cell["status"] = status
                cell["content"] = content
                cell["updated_at"] = _now()
                _write_json(path, cells)
                return cell
        # Not found — insert
        new_cell = {**_make_cell(review_id, document_id, column_index), "status": status, "content": content}
        cells.append(new_cell)
        _write_json(path, cells)
        return new_cell


def clear_cells(review_id: str, document_ids: list[str]) -> None:
    lock = _review_lock(review_id)
    with lock:
        path = REVIEWS_DIR / review_id / "cells.json"
        cells: list[dict] = _read_json(path) if path.exists() else []
        for cell in cells:
            if cell["document_id"] in document_ids:
                cell["status"] = "pending"
                cell["content"] = None
                cell["updated_at"] = _now()
        _write_json(path, cells)


def seed_cells_for_new_docs(review_id: str, new_doc_ids: list[str], columns: list[dict]) -> None:
    """Add pending cells for newly added documents without touching existing cells."""
    lock = _review_lock(review_id)
    with lock:
        path = REVIEWS_DIR / review_id / "cells.json"
        cells: list[dict] = _read_json(path) if path.exists() else []
        existing_keys = {(c["document_id"], c["column_index"]) for c in cells}
        for doc_id in new_doc_ids:
            for col in columns:
                key = (doc_id, col["index"])
                if key not in existing_keys:
                    cells.append(_make_cell(review_id, doc_id, col["index"]))
        _write_json(path, cells)


def seed_cells_for_new_columns(review_id: str, doc_ids: list[str], new_columns: list[dict]) -> None:
    """Add pending cells for newly added columns without touching existing cells."""
    lock = _review_lock(review_id)
    with lock:
        path = REVIEWS_DIR / review_id / "cells.json"
        cells: list[dict] = _read_json(path) if path.exists() else []
        existing_keys = {(c["document_id"], c["column_index"]) for c in cells}
        for doc_id in doc_ids:
            for col in new_columns:
                key = (doc_id, col["index"])
                if key not in existing_keys:
                    cells.append(_make_cell(review_id, doc_id, col["index"]))
        _write_json(path, cells)


def remove_cells_for_docs(review_id: str, doc_ids: list[str]) -> None:
    lock = _review_lock(review_id)
    with lock:
        path = REVIEWS_DIR / review_id / "cells.json"
        cells: list[dict] = _read_json(path) if path.exists() else []
        cells = [c for c in cells if c["document_id"] not in doc_ids]
        _write_json(path, cells)


def remove_cells_for_columns(review_id: str, column_indices: list[int]) -> None:
    lock = _review_lock(review_id)
    with lock:
        path = REVIEWS_DIR / review_id / "cells.json"
        cells: list[dict] = _read_json(path) if path.exists() else []
        cells = [c for c in cells if c["column_index"] not in column_indices]
        _write_json(path, cells)


# ---------------------------------------------------------------------------
# Chats
# ---------------------------------------------------------------------------

def _chat_path(review_id: str, chat_id: str) -> Path:
    return REVIEWS_DIR / review_id / "chats" / f"{chat_id}.json"


def create_chat(review_id: str, title: str | None = None) -> dict:
    chat_id = _new_id()
    now = _now()
    chat = {
        "id": chat_id,
        "review_id": review_id,
        "title": title,
        "messages": [],
        "created_at": now,
        "updated_at": now,
    }
    _write_json(_chat_path(review_id, chat_id), chat)
    return chat


def get_chat(review_id: str, chat_id: str) -> dict | None:
    path = _chat_path(review_id, chat_id)
    if not path.exists():
        return None
    return _read_json(path)


def list_chats(review_id: str) -> list[dict]:
    chats_dir = REVIEWS_DIR / review_id / "chats"
    if not chats_dir.exists():
        return []
    chats = []
    for p in chats_dir.glob("*.json"):
        try:
            c = _read_json(p)
            # Return metadata only (no messages)
            chats.append({k: v for k, v in c.items() if k != "messages"})
        except Exception:
            pass
    return sorted(chats, key=lambda c: c.get("updated_at", ""), reverse=True)


def delete_chat(review_id: str, chat_id: str) -> None:
    path = _chat_path(review_id, chat_id)
    if path.exists():
        path.unlink()


def add_message(review_id: str, chat_id: str, role: str, content: Any, annotations: list | None = None) -> dict:
    path = _chat_path(review_id, chat_id)
    chat = _read_json(path)
    msg = {
        "id": _new_id(),
        "chat_id": chat_id,
        "role": role,
        "content": content,
        "annotations": annotations,
        "created_at": _now(),
    }
    chat["messages"].append(msg)
    chat["updated_at"] = _now()
    _write_json(path, chat)
    return msg


def get_messages(review_id: str, chat_id: str) -> list[dict]:
    chat = get_chat(review_id, chat_id)
    if chat is None:
        return []
    return chat.get("messages", [])


def update_chat(review_id: str, chat_id: str, **fields) -> None:
    path = _chat_path(review_id, chat_id)
    if not path.exists():
        return
    chat = _read_json(path)
    chat.update(fields)
    chat["updated_at"] = _now()
    _write_json(path, chat)
