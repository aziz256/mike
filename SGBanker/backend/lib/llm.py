"""
Azure OpenAI wrapper for SGBanker.
Reads all config from .env — no credentials in code.
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable, Generator, Iterator

from dotenv import load_dotenv
from openai import AzureOpenAI, NOT_GIVEN

load_dotenv()


# ---------------------------------------------------------------------------
# Client factory
# ---------------------------------------------------------------------------

def _client() -> AzureOpenAI:
    return AzureOpenAI(
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        api_key=os.environ["AZURE_OPENAI_API_KEY"],
        api_version=os.environ.get("AZURE_OPENAI_API_VERSION", "2024-02-01"),
    )


TABULAR_DEPLOYMENT = os.environ.get("AZURE_OPENAI_TABULAR_DEPLOYMENT", "gpt-4o")
TITLE_DEPLOYMENT = os.environ.get("AZURE_OPENAI_TITLE_DEPLOYMENT", "gpt-4o-mini")


# ---------------------------------------------------------------------------
# Simple completion (non-streaming)
# ---------------------------------------------------------------------------

def complete_text(
    prompt: str,
    system: str = "You are a helpful assistant.",
    max_tokens: int = 512,
    model: str | None = None,
) -> str:
    resp = _client().chat.completions.create(
        model=model or TITLE_DEPLOYMENT,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        max_tokens=max_tokens,
        temperature=0,
    )
    return (resp.choices[0].message.content or "").strip()


# ---------------------------------------------------------------------------
# Streaming content (no tools) — yields text deltas
# ---------------------------------------------------------------------------

def stream_completion(
    system: str,
    user: str,
    model: str | None = None,
    max_tokens: int = 4096,
) -> Generator[str, None, None]:
    """Yield text delta strings from a streaming completion."""
    stream = _client().chat.completions.create(
        model=model or TABULAR_DEPLOYMENT,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=max_tokens,
        temperature=0,
        stream=True,
    )
    for chunk in stream:
        if chunk.choices:
            delta = chunk.choices[0].delta
            if delta.content:
                yield delta.content


# ---------------------------------------------------------------------------
# Streaming chat with tool-call loop
# ---------------------------------------------------------------------------

# Tool definitions for the tabular chat agent
TABULAR_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_table_cells",
            "description": (
                "Read specific cells from the tabular review grid. "
                "Always call this before answering questions about cell content."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "row_indices": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "0-based row (document) indices to read. Use [] to read all rows.",
                    },
                    "col_indices": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "0-based column indices to read. Use [] to read all columns.",
                    },
                },
                "required": ["row_indices", "col_indices"],
            },
        },
    }
]


def execute_read_table_cells(
    args: dict,
    tabular_store: dict,
) -> str:
    """Execute the read_table_cells tool and return a JSON string result."""
    row_indices: list[int] = args.get("row_indices") or list(range(len(tabular_store["documents"])))
    col_indices: list[int] = args.get("col_indices") or list(range(len(tabular_store["columns"])))

    if not row_indices:
        row_indices = list(range(len(tabular_store["documents"])))
    if not col_indices:
        col_indices = list(range(len(tabular_store["columns"])))

    result = []
    for row_idx in row_indices:
        if row_idx >= len(tabular_store["documents"]):
            continue
        doc = tabular_store["documents"][row_idx]
        for col_idx in col_indices:
            if col_idx >= len(tabular_store["columns"]):
                continue
            col = tabular_store["columns"][col_idx]
            cell_key = f"{col['index']}:{doc['id']}"
            cell = tabular_store["cells"].get(cell_key)
            result.append({
                "row_index": row_idx,
                "col_index": col_idx,
                "document": doc["filename"],
                "column": col["name"],
                "status": cell["status"] if cell else "pending",
                "summary": cell["content"]["summary"] if (cell and cell.get("content")) else None,
                "flag": cell["content"]["flag"] if (cell and cell.get("content")) else None,
                "reasoning": cell["content"]["reasoning"] if (cell and cell.get("content")) else None,
            })
    return json.dumps(result, ensure_ascii=False)


def stream_chat_with_tools(
    messages: list[dict],
    tabular_store: dict,
    on_event: Callable[[dict], None],
    model: str | None = None,
) -> tuple[str, list[dict]]:
    """
    Agentic chat loop with tool calling.

    Calls on_event({type: "text_delta", text: "..."}) for each streamed token.
    Returns (full_text, annotations) when the loop finishes.
    """
    client = _client()
    deployment = model or TABULAR_DEPLOYMENT
    full_text = ""

    while True:
        # ---- Streaming call ------------------------------------------------
        content_buffer = ""
        tool_calls_acc: dict[int, dict] = {}  # index → {id, name, arguments}
        finish_reason = None

        stream = client.chat.completions.create(
            model=deployment,
            messages=messages,
            tools=TABULAR_TOOLS,
            tool_choice="auto",
            stream=True,
            temperature=0,
        )

        for chunk in stream:
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            delta = choice.delta
            finish_reason = choice.finish_reason or finish_reason

            if delta.content:
                content_buffer += delta.content
                full_text += delta.content
                on_event({"type": "text_delta", "text": delta.content})

            if delta.tool_calls:
                for tc in delta.tool_calls:
                    idx = tc.index
                    if idx not in tool_calls_acc:
                        tool_calls_acc[idx] = {
                            "id": tc.id or "",
                            "name": tc.function.name or "" if tc.function else "",
                            "arguments": "",
                        }
                    if tc.id:
                        tool_calls_acc[idx]["id"] = tc.id
                    if tc.function:
                        if tc.function.name:
                            tool_calls_acc[idx]["name"] = tc.function.name
                        if tc.function.arguments:
                            tool_calls_acc[idx]["arguments"] += tc.function.arguments

        # ---- Handle finish -------------------------------------------------
        if finish_reason == "tool_calls" and tool_calls_acc:
            # Append assistant message with tool_calls
            tool_calls_list = [
                {
                    "id": tc["id"],
                    "type": "function",
                    "function": {"name": tc["name"], "arguments": tc["arguments"]},
                }
                for tc in tool_calls_acc.values()
            ]
            messages.append({
                "role": "assistant",
                "content": content_buffer or None,
                "tool_calls": tool_calls_list,
            })

            # Execute each tool and append results
            for tc in tool_calls_acc.values():
                try:
                    args = json.loads(tc["arguments"])
                except json.JSONDecodeError:
                    args = {}

                if tc["name"] == "read_table_cells":
                    result_str = execute_read_table_cells(args, tabular_store)
                    on_event({"type": "tool_call", "tool": "read_table_cells", "args": args})
                else:
                    result_str = json.dumps({"error": f"Unknown tool: {tc['name']}"})

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": result_str,
                })
            # Loop again
            continue

        # ---- Done ----------------------------------------------------------
        break

    # Parse <CITATIONS> block from full_text
    annotations = _extract_tabular_annotations(full_text, tabular_store)
    return full_text, annotations


# ---------------------------------------------------------------------------
# Citation parsing for chat
# ---------------------------------------------------------------------------

import re

_CITATIONS_BLOCK_RE = re.compile(r"<CITATIONS>\s*([\s\S]*?)\s*</CITATIONS>")


def _extract_tabular_annotations(text: str, tabular_store: dict) -> list[dict]:
    match = _CITATIONS_BLOCK_RE.search(text)
    if not match:
        return []
    try:
        raw = json.loads(match.group(1))
    except json.JSONDecodeError:
        return []
    annotations = []
    for c in raw:
        col_idx = c.get("col_index", 0)
        row_idx = c.get("row_index", 0)
        annotations.append({
            "type": "tabular_citation",
            "ref": c.get("ref", 0),
            "col_index": col_idx,
            "row_index": row_idx,
            "col_name": tabular_store["columns"][col_idx]["name"] if col_idx < len(tabular_store["columns"]) else f"Col {col_idx}",
            "doc_name": tabular_store["documents"][row_idx]["filename"] if row_idx < len(tabular_store["documents"]) else f"Row {row_idx}",
            "quote": c.get("quote", ""),
        })
    return annotations
