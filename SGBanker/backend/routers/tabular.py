"""
Tabular Review router — all review CRUD, generation, chat.

Generation uses background threads + polling:
  POST /{id}/generate  → starts threads, returns immediately
  GET  /{id}           → client polls for live cell statuses

Chat uses Server-Sent Events (SSE):
  POST /{id}/chat      → StreamingResponse text/event-stream
"""

from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse

from lib import db
from lib.column_formats import format_prompt_suffix
from lib.extract import extract_document_markdown
from lib.llm import (
    TABULAR_TOOLS,
    TITLE_DEPLOYMENT,
    complete_text,
    stream_chat_with_tools,
    stream_completion,
)
from lib.workflows import BUILT_IN_WORKFLOWS

router = APIRouter(prefix="/tabular-review", tags=["tabular"])

# ---------------------------------------------------------------------------
# In-memory generation status (review_id → True/False)
# ---------------------------------------------------------------------------

_generating: dict[str, bool] = {}
_gen_lock = threading.Lock()


# ---------------------------------------------------------------------------
# LLM extraction helpers
# ---------------------------------------------------------------------------

EXTRACTION_SYSTEM = """You are a legal document analyst. Return ONLY valid JSON:
{"summary": string, "flag": "green"|"grey"|"yellow"|"red", "reasoning": string}

The "summary" and "reasoning" field values may use markdown formatting — the values are still plain JSON strings (escape newlines as \\n).

The "summary" field must contain only the extracted value with inline citations — no explanation or reasoning. Every factual claim in "summary" must be followed immediately by a citation in the format [[page:N||quote:exact quoted text]], where N is the page number and the quote is a short verbatim excerpt (≤ 25 words). The quote must be narrowly scoped to the specific claim it supports. All reasoning and explanation belongs in "reasoning" only, which may also contain citations."""

ALL_COLUMNS_SYSTEM = """You are a legal document analyst. Extract information for each column listed below.

For each column, output exactly one minified JSON object on its own line (no line breaks inside the JSON), then a newline. Process columns in order and output each result as soon as you finish it.

Line format:
{"column_index": <N>, "summary": <string>, "flag": <"green"|"grey"|"yellow"|"red">, "reasoning": <string>}

Rules:
- "summary": the extracted value with inline citations [[page:N||quote:verbatim excerpt ≤25 words]] after every factual claim. No explanation or reasoning here.
- "flag": green = standard/favorable, yellow = needs attention, red = problematic/unfavorable, grey = neutral/not found
- "reasoning": brief explanation
- Escape newlines as \\n inside JSON strings
- Output ONLY the JSON lines. Do NOT wrap in code fences."""


def _parse_cell_content(raw: Any) -> dict | None:
    if not raw:
        return None
    if isinstance(raw, dict) and "summary" in raw:
        return raw
    if isinstance(raw, str):
        try:
            p = json.loads(raw)
            return {
                "summary": str(p.get("summary") or p.get("value") or "").strip(),
                "flag": p.get("flag", "grey"),
                "reasoning": str(p.get("reasoning") or ""),
            }
        except Exception:
            return {"summary": raw.strip()[:500], "flag": "grey", "reasoning": ""}
    return None


def _query_all_columns_sync(
    filename: str,
    document_text: str,
    columns: list[dict],
) -> dict[int, dict]:
    """Single LLM call for all columns. Returns {column_index: result}."""
    cols_desc = []
    for col in columns:
        suffix = format_prompt_suffix(col.get("format"), col.get("tags"))
        full_prompt = f"{col['prompt']}{suffix} If not found, state \"Not Found\"."
        cols_desc.append(f"Column {col['index']} — \"{col['name']}\": {full_prompt}")

    user = f"Document: {filename}\n\n{document_text[:120_000]}\n\n---\nColumns to extract:\n" + "\n".join(cols_desc)

    content_buffer = ""
    results: dict[int, dict] = {}

    for delta in stream_completion(system=ALL_COLUMNS_SYSTEM, user=user, max_tokens=4096):
        content_buffer += delta
        while "\n" in content_buffer:
            line, content_buffer = content_buffer.split("\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
                col_idx = parsed.get("column_index")
                if isinstance(col_idx, int):
                    results[col_idx] = {
                        "summary": str(parsed.get("summary") or "").strip() or "Not addressed",
                        "flag": parsed.get("flag", "grey"),
                        "reasoning": str(parsed.get("reasoning") or ""),
                    }
            except json.JSONDecodeError:
                pass

    # Handle any remaining buffer
    if content_buffer.strip():
        try:
            parsed = json.loads(content_buffer.strip())
            col_idx = parsed.get("column_index")
            if isinstance(col_idx, int):
                results[col_idx] = {
                    "summary": str(parsed.get("summary") or "").strip() or "Not addressed",
                    "flag": parsed.get("flag", "grey"),
                    "reasoning": str(parsed.get("reasoning") or ""),
                }
        except Exception:
            pass

    return results


def _process_document(review_id: str, doc_id: str, columns: list[dict]) -> None:
    """Process one document — runs in a thread pool worker."""
    doc = db.get_document(doc_id)
    if not doc:
        for col in columns:
            db.upsert_cell(review_id, doc_id, col["index"], "error")
        return

    try:
        text = extract_document_markdown(doc["file_path"], doc["file_type"])
    except Exception as e:
        print(f"[tabular] extraction error doc={doc_id}: {e}")
        text = ""

    cols_to_process = []
    cells = db.get_cells(review_id)
    cell_map = {(c["document_id"], c["column_index"]): c for c in cells}
    for col in columns:
        cell = cell_map.get((doc_id, col["index"]))
        if cell and cell.get("status") == "done" and cell.get("content"):
            continue
        cols_to_process.append(col)

    if not cols_to_process:
        return

    try:
        results = _query_all_columns_sync(doc["filename"], text, cols_to_process)
        for col in cols_to_process:
            result = results.get(col["index"])
            if result:
                db.upsert_cell(review_id, doc_id, col["index"], "done", result)
            else:
                db.upsert_cell(review_id, doc_id, col["index"], "error")
    except Exception as e:
        print(f"[tabular] LLM error doc={doc_id}: {e}")
        for col in cols_to_process:
            db.upsert_cell(review_id, doc_id, col["index"], "error")


def _run_generation(review_id: str) -> None:
    """Background generation task — parallel across all documents."""
    with _gen_lock:
        _generating[review_id] = True

    try:
        review = db.get_review(review_id)
        if not review:
            return

        cells = db.get_cells(review_id)
        columns: list[dict] = review.get("columns_config") or []
        if not columns:
            return

        doc_ids = list({c["document_id"] for c in cells})
        if not doc_ids:
            # Fall back to review.document_ids
            doc_ids = review.get("document_ids") or []

        # Mark all non-done cells as generating
        for cell in cells:
            if cell.get("status") != "done":
                db.upsert_cell(review_id, cell["document_id"], cell["column_index"], "generating")

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {
                executor.submit(_process_document, review_id, doc_id, columns): doc_id
                for doc_id in doc_ids
            }
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as e:
                    print(f"[tabular] generation worker error: {e}")
    finally:
        with _gen_lock:
            _generating[review_id] = False


def _query_single_cell(
    filename: str,
    document_text: str,
    column: dict,
) -> dict | None:
    """Single-column extraction (used by regenerate-cell endpoint)."""
    suffix = format_prompt_suffix(column.get("format"), column.get("tags"))
    full_prompt = f"{column['prompt']}{suffix} If not found, state \"Not Found\". Leave all reasoning in the \"reasoning\" field only."

    user = f"Document: {filename}\n\n{document_text[:120_000]}\n\n---\nInstruction: {full_prompt}"
    raw = ""
    for delta in stream_completion(system=EXTRACTION_SYSTEM, user=user, max_tokens=2048):
        raw += delta

    raw = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        parsed = json.loads(raw)
        return {
            "summary": str(parsed.get("summary") or parsed.get("value") or "").strip() or "Not addressed",
            "flag": parsed.get("flag", "grey"),
            "reasoning": str(parsed.get("reasoning") or ""),
        }
    except Exception:
        return {"summary": raw[:500], "flag": "grey", "reasoning": ""} if raw else None


# ---------------------------------------------------------------------------
# Chat helpers
# ---------------------------------------------------------------------------

def _build_tabular_store(review_id: str) -> dict:
    review = db.get_review(review_id)
    cells_raw = db.get_cells(review_id)
    columns = sorted(review.get("columns_config") or [], key=lambda c: c["index"])

    doc_ids = list({c["document_id"] for c in cells_raw})
    docs = [d for d in [db.get_document(did) for did in doc_ids] if d]
    docs.sort(key=lambda d: d.get("created_at", ""))

    cells_map: dict[str, dict] = {}
    for cell in cells_raw:
        key = f"{cell['column_index']}:{cell['document_id']}"
        cells_map[key] = cell

    return {
        "columns": columns,
        "documents": docs,
        "cells": cells_map,
    }


def _build_tabular_system_prompt(review_title: str, tabular_store: dict) -> str:
    doc_list = "\n".join(f"- ROW:{i} \"{d['filename']}\"" for i, d in enumerate(tabular_store["documents"]))
    col_list = "\n".join(f"- COL:{i} \"{c['name']}\"" for i, c in enumerate(tabular_store["columns"]))

    return f"""You are an AI legal assistant helping with the tabular review titled "{review_title}".

The review extracts specific fields from multiple legal documents into a structured table.
You do NOT have the cell content yet — call read_table_cells to fetch the cells you need before answering.

DOCUMENTS (rows):
{doc_list or "- (none)"}

COLUMNS (fields):
{col_list or "- (none)"}

TABULAR CITATION INSTRUCTIONS:
When you reference specific cell content, place a numbered marker [1], [2], etc. inline in your prose.

After your complete response, append a <CITATIONS> block:

<CITATIONS>
[
  {{"ref": 1, "col_index": 0, "row_index": 2, "quote": "verbatim text from the cell"}},
  {{"ref": 2, "col_index": 1, "row_index": 0, "quote": "another excerpt"}}
]
</CITATIONS>

Rules:
- col_index and row_index are 0-based
- Only cite cells you have read via read_table_cells
- Omit <CITATIONS> if you make no citations
- Do not fabricate cell content
- Answer in clear, concise prose. You may use markdown."""


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

# GET /tabular-review — list all reviews
@router.get("")
def list_reviews_route():
    reviews = db.list_reviews()
    # Attach live generation status
    for r in reviews:
        r["generating"] = _generating.get(r["id"], False)
    return reviews


# POST /tabular-review — create
@router.post("", status_code=201)
def create_review_route(body: dict):
    title: str = body.get("title") or "Untitled Review"
    document_ids: list[str] = body.get("document_ids") or []
    columns_config: list[dict] = body.get("columns_config") or []
    workflow_id: str | None = body.get("workflow_id")

    review = db.create_review(
        title=title,
        document_ids=document_ids,
        columns_config=columns_config,
        workflow_id=workflow_id,
    )
    return review


# POST /tabular-review/prompt — AI-generate a column prompt (must come before /{id})
@router.post("/prompt")
def generate_prompt_route(body: dict):
    title: str = (body.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="title is required")

    fmt: str = body.get("format") or "text"
    document_name: str = body.get("documentName") or ""
    tags: list[str] = body.get("tags") or []

    format_descriptions = {
        "text": "free-form text",
        "bulleted_list": "a bulleted list",
        "number": "a single number",
        "percentage": "a percentage value",
        "monetary_amount": "a monetary amount",
        "currency": "a currency code",
        "yes_no": "Yes or No",
        "date": "a date",
        "tag": f"one of these tags: {', '.join(tags)}" if tags else "a tag",
    }
    format_hint = format_descriptions.get(fmt, "free-form text")
    doc_note = f"\nDocument type/name: {document_name}" if document_name else ""
    tags_note = f"\nAvailable tags: {', '.join(tags)}" if fmt == "tag" and tags else ""

    user_message = (
        f"Column title: {title}"
        f"{doc_note}"
        f"\nExpected response format: {format_hint}"
        f"{tags_note}"
        f"\n\nWrite the best extraction prompt for a legal tabular review column with this title. "
        f"Do NOT include any instruction about the response format in the prompt."
    )

    try:
        raw = complete_text(
            prompt=user_message,
            system='You write high-quality column prompts for legal tabular review workflows. Return only valid JSON with a single field: {"prompt": string}. The prompt must focus solely on what to extract — never on how to format the response.',
            max_tokens=512,
        )
        raw = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(raw)
        if isinstance(parsed.get("prompt"), str) and parsed["prompt"].strip():
            return {"prompt": parsed["prompt"].strip(), "source": "llm"}
        raise HTTPException(status_code=502, detail="LLM returned an empty prompt")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to generate prompt: {e}")


# GET /tabular-review/workflows — list built-in workflow templates
@router.get("/workflows")
def list_workflows_route():
    return BUILT_IN_WORKFLOWS


# GET /tabular-review/{id}
@router.get("/{review_id}")
def get_review_route(review_id: str):
    review = db.get_review(review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    cells = db.get_cells(review_id)

    doc_ids = list({c["document_id"] for c in cells})
    if not doc_ids:
        doc_ids = review.get("document_ids") or []
    docs = [d for d in [db.get_document(did) for did in doc_ids] if d]

    review["generating"] = _generating.get(review_id, False)
    return {
        "review": review,
        "cells": [
            {**c, "content": _parse_cell_content(c.get("content"))}
            for c in cells
        ],
        "documents": docs,
    }


# PATCH /tabular-review/{id}
@router.patch("/{review_id}")
def update_review_route(review_id: str, body: dict):
    review = db.get_review(review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")

    updates: dict[str, Any] = {}
    if "title" in body:
        updates["title"] = body["title"]
    if "columns_config" in body:
        updates["columns_config"] = body["columns_config"]
    if "document_ids" in body:
        updates["document_ids"] = body["document_ids"]

    updated = db.update_review(review_id, **updates)

    # Sync cells when columns or docs change
    if "columns_config" in body:
        old_indices = {c["index"] for c in (review.get("columns_config") or [])}
        new_indices = {c["index"] for c in (body["columns_config"] or [])}
        removed = old_indices - new_indices
        added_cols = [c for c in body["columns_config"] if c["index"] not in old_indices]
        if removed:
            db.remove_cells_for_columns(review_id, list(removed))
        if added_cols:
            existing_doc_ids = list({c["document_id"] for c in db.get_cells(review_id)})
            if not existing_doc_ids:
                existing_doc_ids = review.get("document_ids") or []
            db.seed_cells_for_new_columns(review_id, existing_doc_ids, added_cols)

    if "document_ids" in body:
        old_ids = set(review.get("document_ids") or [])
        new_ids = set(body["document_ids"] or [])
        removed_docs = list(old_ids - new_ids)
        added_docs = list(new_ids - old_ids)
        if removed_docs:
            db.remove_cells_for_docs(review_id, removed_docs)
        if added_docs:
            current_columns = updated.get("columns_config") or []
            db.seed_cells_for_new_docs(review_id, added_docs, current_columns)

    return updated


# DELETE /tabular-review/{id}
@router.delete("/{review_id}", status_code=204)
def delete_review_route(review_id: str):
    review = db.get_review(review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    db.delete_review(review_id)


# POST /tabular-review/{id}/generate — start background generation
@router.post("/{review_id}/generate")
def generate_route(review_id: str, background_tasks: BackgroundTasks):
    review = db.get_review(review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")

    if _generating.get(review_id):
        return {"status": "already_running"}

    background_tasks.add_task(_run_generation, review_id)
    return {"status": "started"}


# POST /tabular-review/{id}/clear-cells
@router.post("/{review_id}/clear-cells")
def clear_cells_route(review_id: str, body: dict):
    review = db.get_review(review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    doc_ids: list[str] = body.get("document_ids") or []
    if not doc_ids:
        raise HTTPException(status_code=400, detail="document_ids is required")
    db.clear_cells(review_id, doc_ids)
    return {"status": "cleared"}


# POST /tabular-review/{id}/regenerate-cell
@router.post("/{review_id}/regenerate-cell")
def regenerate_cell_route(review_id: str, body: dict):
    review = db.get_review(review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")

    doc_id: str = body.get("document_id") or ""
    col_index: int = body.get("column_index")
    if col_index is None or not doc_id:
        raise HTTPException(status_code=400, detail="document_id and column_index are required")

    columns: list[dict] = review.get("columns_config") or []
    column = next((c for c in columns if c["index"] == col_index), None)
    if not column:
        raise HTTPException(status_code=400, detail="Column not found")

    doc = db.get_document(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    db.upsert_cell(review_id, doc_id, col_index, "generating")
    try:
        text = extract_document_markdown(doc["file_path"], doc["file_type"])
        result = _query_single_cell(doc["filename"], text, column)
        if result:
            db.upsert_cell(review_id, doc_id, col_index, "done", result)
            return result
        else:
            db.upsert_cell(review_id, doc_id, col_index, "error")
            raise HTTPException(status_code=500, detail="Generation failed")
    except HTTPException:
        raise
    except Exception as e:
        db.upsert_cell(review_id, doc_id, col_index, "error")
        raise HTTPException(status_code=500, detail=str(e))


# GET /tabular-review/{id}/export — Excel download
@router.get("/{review_id}/export")
def export_excel_route(review_id: str):
    review = db.get_review(review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")

    cells = db.get_cells(review_id)
    columns = sorted(review.get("columns_config") or [], key=lambda c: c["index"])

    doc_ids = list({c["document_id"] for c in cells})
    if not doc_ids:
        doc_ids = review.get("document_ids") or []
    docs = [d for d in [db.get_document(did) for did in doc_ids] if d]

    cell_map: dict[str, dict] = {}
    for cell in cells:
        cell_map[f"{cell['document_id']}:{cell['column_index']}"] = cell

    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    FLAG_COLORS = {
        "green":  "FFD1FAE5",
        "yellow": "FFFEF3C7",
        "red":    "FFFEE2E2",
        "grey":   "FFF3F4F6",
    }

    PAGE_CIT_RE = re.compile(r"\[\[page:\d+\|\|(?:quote:)?[^\]]+\]\]")
    PILL_RE = re.compile(r"\[\[([^\]]+)\]\]")

    def clean_summary(text: str | None) -> str:
        if not text:
            return ""
        text = PAGE_CIT_RE.sub("", text)
        text = PILL_RE.sub(r"\1", text)
        return re.sub(r"[ \t]+", " ", text).strip()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Review"

    header_font = Font(bold=True)
    header_fill = PatternFill("solid", fgColor="FFF3F4F6")

    headers = ["Document"] + [c["name"] for c in columns]
    for col_num, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_num, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(vertical="center")

    for row_num, doc in enumerate(docs, 2):
        ws.cell(row=row_num, column=1, value=doc["filename"])
        for col_pos, col in enumerate(columns, 2):
            raw_cell = cell_map.get(f"{doc['id']}:{col['index']}")
            content = _parse_cell_content(raw_cell.get("content") if raw_cell else None)
            flag = content.get("flag", "grey") if content else "grey"
            summary_text = clean_summary(content.get("summary") if content else None)
            xls_cell = ws.cell(row=row_num, column=col_pos, value=summary_text)
            xls_cell.fill = PatternFill("solid", fgColor=FLAG_COLORS.get(flag, FLAG_COLORS["grey"]))
            xls_cell.alignment = Alignment(vertical="top", wrap_text=True)

    ws.column_dimensions["A"].width = 40
    for i in range(len(columns)):
        col_letter = ws.cell(row=1, column=i + 2).column_letter
        ws.column_dimensions[col_letter].width = 40

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)

    safe_title = re.sub(r'[\\/:*?"<>|]', "", review.get("title") or "Review").strip()[:80] or "Review"
    filename = f"{safe_title}.xlsx"

    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------

# GET /tabular-review/{id}/chats
@router.get("/{review_id}/chats")
def list_chats_route(review_id: str):
    review = db.get_review(review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    return db.list_chats(review_id)


# DELETE /tabular-review/{id}/chats/{chat_id}
@router.delete("/{review_id}/chats/{chat_id}", status_code=204)
def delete_chat_route(review_id: str, chat_id: str):
    db.delete_chat(review_id, chat_id)


# GET /tabular-review/{id}/chats/{chat_id}/messages
@router.get("/{review_id}/chats/{chat_id}/messages")
def get_messages_route(review_id: str, chat_id: str):
    return db.get_messages(review_id, chat_id)


# POST /tabular-review/{id}/chat — SSE streaming
@router.post("/{review_id}/chat")
def chat_route(review_id: str, body: dict):
    review = db.get_review(review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")

    messages: list[dict] = body.get("messages") or []
    chat_id: str | None = body.get("chat_id")

    last_user = next((m for m in reversed(messages) if m.get("role") == "user"), None)
    if not last_user or not (last_user.get("content") or "").strip():
        raise HTTPException(status_code=400, detail="messages must include a user message")

    tabular_store = _build_tabular_store(review_id)

    # Create or find chat record
    if chat_id:
        chat = db.get_chat(review_id, chat_id)
        if not chat:
            chat_id = None

    if not chat_id:
        chat = db.create_chat(review_id)
        chat_id = chat["id"]

    # Persist user message
    db.add_message(review_id, chat_id, "user", last_user["content"])

    system_prompt = _build_tabular_system_prompt(
        review.get("title") or "Untitled Review",
        tabular_store,
    )

    api_messages: list[dict] = [{"role": "system", "content": system_prompt}]
    for m in messages:
        api_messages.append({"role": m["role"], "content": m.get("content") or ""})

    is_first_exchange = sum(1 for m in messages if m.get("role") == "user") == 1

    def event_generator():
        yield f"data: {json.dumps({'type': 'chat_id', 'chatId': chat_id})}\n\n"

        events: list[dict] = []
        full_text = ""
        annotations: list[dict] = []

        def on_event(event: dict):
            nonlocal full_text
            events.append(event)
            if event["type"] == "text_delta":
                full_text += event["text"]

        try:
            full_text, annotations = stream_chat_with_tools(
                messages=api_messages,
                tabular_store=tabular_store,
                on_event=lambda e: (
                    events.append(e),
                    (yield f"data: {json.dumps(e)}\n\n") if False else None,
                ),
            )
            # stream_chat_with_tools is sync — re-emit collected events
            for e in events:
                yield f"data: {json.dumps(e)}\n\n"

            if annotations:
                yield f"data: {json.dumps({'type': 'annotations', 'annotations': annotations})}\n\n"

        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"

        # Persist assistant message
        db.add_message(review_id, chat_id, "assistant", events, annotations or None)
        db.update_chat(review_id, chat_id)

        # Auto-title on first exchange
        if is_first_exchange and last_user.get("content"):
            try:
                raw_title = complete_text(
                    prompt=f"Generate a short title (4-6 words) for a chat that starts with:\n\n{last_user['content']}\n\nReturn only the title, no punctuation, no quotes.",
                    max_tokens=64,
                )
                if raw_title:
                    db.update_chat(review_id, chat_id, title=raw_title.strip()[:80])
                    yield f"data: {json.dumps({'type': 'chat_title', 'chatId': chat_id, 'title': raw_title.strip()[:80]})}\n\n"
            except Exception:
                pass

        yield "data: [DONE]\n\n"

    # Run the sync generator in a thread-safe manner
    # We collect all events first (sync LLM call) then stream them
    def sync_event_generator():
        yield f"data: {json.dumps({'type': 'chat_id', 'chatId': chat_id})}\n\n"

        events: list[dict] = []

        def on_event(event: dict):
            events.append(event)

        try:
            full_text, annotations = stream_chat_with_tools(
                messages=api_messages,
                tabular_store=tabular_store,
                on_event=on_event,
            )

            for e in events:
                yield f"data: {json.dumps(e)}\n\n"

            if annotations:
                yield f"data: {json.dumps({'type': 'annotations', 'annotations': annotations})}\n\n"

        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"
            full_text = ""
            annotations = []

        db.add_message(review_id, chat_id, "assistant", events, annotations if annotations else None)
        db.update_chat(review_id, chat_id)

        if is_first_exchange and last_user.get("content"):
            try:
                raw_title = complete_text(
                    prompt=f"Generate a short title (4-6 words) for a chat that starts with:\n\n{last_user['content']}\n\nReturn only the title, no punctuation, no quotes.",
                    max_tokens=64,
                )
                if raw_title:
                    db.update_chat(review_id, chat_id, title=raw_title.strip()[:80])
                    yield f"data: {json.dumps({'type': 'chat_title', 'chatId': chat_id, 'title': raw_title.strip()[:80]})}\n\n"
            except Exception:
                pass

        yield "data: [DONE]\n\n"

    return StreamingResponse(
        sync_event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
