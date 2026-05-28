"""
API client library for the SGBanker frontend.
All calls go to the FastAPI backend at BASE_URL.
"""

from __future__ import annotations

import json
from typing import Any, Generator

import requests

BASE_URL = "http://localhost:8000"


def _get(path: str, **params) -> Any:
    r = requests.get(f"{BASE_URL}{path}", params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def _post(path: str, body: Any = None, timeout: int = 60) -> Any:
    r = requests.post(f"{BASE_URL}{path}", json=body, timeout=timeout)
    r.raise_for_status()
    return r.json()


def _patch(path: str, body: Any) -> Any:
    r = requests.patch(f"{BASE_URL}{path}", json=body, timeout=30)
    r.raise_for_status()
    return r.json()


def _delete(path: str) -> None:
    r = requests.delete(f"{BASE_URL}{path}", timeout=30)
    r.raise_for_status()


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

def upload_document(filename: str, file_bytes: bytes, mime_type: str = "application/octet-stream") -> dict:
    r = requests.post(
        f"{BASE_URL}/documents/upload",
        files={"file": (filename, file_bytes, mime_type)},
        timeout=60,
    )
    r.raise_for_status()
    return r.json()


def list_documents() -> list[dict]:
    return _get("/documents")


def delete_document(doc_id: str) -> None:
    _delete(f"/documents/{doc_id}")


# ---------------------------------------------------------------------------
# Tabular Reviews
# ---------------------------------------------------------------------------

def list_reviews() -> list[dict]:
    return _get("/tabular-review")


def create_review(title: str, document_ids: list[str], columns_config: list[dict], workflow_id: str | None = None) -> dict:
    return _post("/tabular-review", {
        "title": title,
        "document_ids": document_ids,
        "columns_config": columns_config,
        "workflow_id": workflow_id,
    })


def get_review(review_id: str) -> dict:
    return _get(f"/tabular-review/{review_id}")


def update_review(review_id: str, **fields) -> dict:
    return _patch(f"/tabular-review/{review_id}", fields)


def delete_review(review_id: str) -> None:
    _delete(f"/tabular-review/{review_id}")


def generate_review(review_id: str) -> dict:
    return _post(f"/tabular-review/{review_id}/generate")


def clear_cells(review_id: str, document_ids: list[str]) -> dict:
    return _post(f"/tabular-review/{review_id}/clear-cells", {"document_ids": document_ids})


def regenerate_cell(review_id: str, document_id: str, column_index: int) -> dict:
    return _post(f"/tabular-review/{review_id}/regenerate-cell", {
        "document_id": document_id,
        "column_index": column_index,
    }, timeout=120)


def generate_column_prompt(title: str, fmt: str = "text", document_name: str = "", tags: list[str] | None = None) -> str:
    result = _post("/tabular-review/prompt", {
        "title": title,
        "format": fmt,
        "documentName": document_name,
        "tags": tags or [],
    })
    return result.get("prompt", "")


def list_workflows() -> list[dict]:
    return _get("/tabular-review/workflows")


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def download_excel(review_id: str) -> bytes:
    r = requests.get(f"{BASE_URL}/tabular-review/{review_id}/export", timeout=60)
    r.raise_for_status()
    return r.content


# ---------------------------------------------------------------------------
# Chats
# ---------------------------------------------------------------------------

def list_chats(review_id: str) -> list[dict]:
    return _get(f"/tabular-review/{review_id}/chats")


def delete_chat(review_id: str, chat_id: str) -> None:
    _delete(f"/tabular-review/{review_id}/chats/{chat_id}")


def get_messages(review_id: str, chat_id: str) -> list[dict]:
    return _get(f"/tabular-review/{review_id}/chats/{chat_id}/messages")


def stream_chat(
    review_id: str,
    messages: list[dict],
    chat_id: str | None = None,
) -> Generator[dict, None, None]:
    """
    Generator that yields parsed SSE event dicts from the chat endpoint.
    Event types: text_delta, tool_call, annotations, chat_id, chat_title, error, [DONE]
    """
    with requests.post(
        f"{BASE_URL}/tabular-review/{review_id}/chat",
        json={"messages": messages, "chat_id": chat_id},
        stream=True,
        timeout=300,
    ) as resp:
        resp.raise_for_status()
        for raw_line in resp.iter_lines():
            if not raw_line:
                continue
            line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
            if not line.startswith("data: "):
                continue
            data = line[6:]
            if data == "[DONE]":
                return
            try:
                yield json.loads(data)
            except json.JSONDecodeError:
                pass
