"""
Review Detail page — grid, cell inspector, chat panel, export.

URL: /2_Review_Detail?review_id=<uuid>
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent.parent))
from lib import api
from lib.citation_utils import parse_citations, render_summary_for_display, strip_citations

st.set_page_config(page_title="Review Detail — SGBanker", page_icon="📋", layout="wide")

# ---------------------------------------------------------------------------
# Resolve review_id — prefer session state (set by list page), fall back to
# query param so direct URL links (e.g. ?review_id=…) still work.
# ---------------------------------------------------------------------------

review_id = st.session_state.get("active_review_id") or st.query_params.get("review_id", "")

if not review_id:
    st.error("No review selected. Go back to the Tabular Reviews list.")
    if st.button("← Back to Reviews"):
        st.session_state.pop("active_review_id", None)
        st.switch_page("pages/1_Tabular_Reviews.py")
    st.stop()

# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------

def _ss(key: str, default):
    if key not in st.session_state:
        st.session_state[key] = default

_ss("review_data", None)
_ss("last_review_id", None)
_ss("show_add_column", False)
_ss("show_add_docs", False)
_ss("show_chat", False)
_ss("chat_messages", [])     # list of {role, content}
_ss("current_chat_id", None)
_ss("chat_history", [])      # list of {id, title}
_ss("selected_chat_id_history", None)
_ss("col_name", "")
_ss("col_prompt", "")
_ss("col_format", "text")
_ss("col_tags_raw", "")
_ss("editing_col_index", None)
_ss("selected_cell_doc_id", None)
_ss("selected_cell_col_index", None)
_ss("poll_generation", False)

# Reset state when navigating to a different review
if st.session_state.last_review_id != review_id:
    st.session_state.review_data = None
    st.session_state.chat_messages = []
    st.session_state.current_chat_id = None
    st.session_state.chat_history = []
    st.session_state.selected_chat_id_history = None
    st.session_state.last_review_id = review_id

# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

def _load_review():
    try:
        data = api.get_review(review_id)
        st.session_state.review_data = data
        return data
    except Exception as e:
        st.error(f"Failed to load review: {e}")
        st.stop()


def _get_data() -> dict:
    if st.session_state.review_data is None:
        return _load_review()
    return st.session_state.review_data


data = _get_data()
review: dict = data["review"]
cells: list[dict] = data["cells"]
documents: list[dict] = data["documents"]
columns: list[dict] = sorted(review.get("columns_config") or [], key=lambda c: c["index"])
is_generating: bool = review.get("generating", False)

# ---------------------------------------------------------------------------
# Auto-poll during generation
# ---------------------------------------------------------------------------

if is_generating or st.session_state.poll_generation:
    st.session_state.poll_generation = True
    time.sleep(2)
    fresh = _load_review()
    review = fresh["review"]
    cells = fresh["cells"]
    documents = fresh["documents"]
    columns = sorted(review.get("columns_config") or [], key=lambda c: c["index"])
    is_generating = review.get("generating", False)
    if not is_generating:
        st.session_state.poll_generation = False
    st.rerun()

# Build cell lookup: (doc_id, col_index) → cell
cell_map: dict[tuple, dict] = {
    (c["document_id"], c["column_index"]): c for c in cells
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

FLAG_EMOJI = {"green": "🟢", "yellow": "🟡", "red": "🔴", "grey": "⚪"}
FLAG_COLORS = {"green": "#D1FAE5", "yellow": "#FEF3C7", "red": "#FEE2E2", "grey": "#F3F4F6"}

FORMAT_OPTIONS = [
    "text", "bulleted_list", "number", "percentage",
    "monetary_amount", "currency", "yes_no", "date", "tag",
]

def _cell_display(cell: dict | None) -> str:
    if cell is None:
        return "⚪ —"
    status = cell.get("status", "pending")
    if status == "pending":
        return "○ pending"
    if status == "generating":
        return "⏳ generating…"
    if status == "error":
        return "❌ error"
    content = cell.get("content") or {}
    flag = content.get("flag", "grey")
    summary = strip_citations(content.get("summary") or "")
    emoji = FLAG_EMOJI.get(flag, "⚪")
    truncated = summary[:80] + "…" if len(summary) > 80 else summary
    return f"{emoji} {truncated}"


def _all_done() -> bool:
    return all(
        cell_map.get((d["id"], c["index"]), {}).get("status") == "done"
        for d in documents for c in columns
    )


def _pending_count() -> int:
    return sum(
        1 for d in documents for c in columns
        if cell_map.get((d["id"], c["index"]), {}).get("status") in ("pending", "error")
    )


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------

st.markdown("---")
if st.button("← Back to Reviews", key="back_btn"):
    st.session_state.pop("active_review_id", None)
    st.switch_page("pages/1_Tabular_Reviews.py")

title = review.get("title") or "Untitled Review"
st.title(f"📋 {title}")

if is_generating:
    done_cells = sum(1 for c in cells if c.get("status") == "done")
    total_cells = len(cells)
    st.info(f"⏳ Generating… {done_cells}/{total_cells} cells complete")
    st.progress(done_cells / max(total_cells, 1))

# ---------------------------------------------------------------------------
# Action bar
# ---------------------------------------------------------------------------

action_cols = st.columns([1, 1, 1, 1, 1, 1, 1])

with action_cols[0]:
    gen_disabled = is_generating or not documents or not columns
    gen_label = "⏳ Running…" if is_generating else "▶ Generate"
    if st.button(gen_label, disabled=gen_disabled, use_container_width=True, type="primary"):
        try:
            result = api.generate_review(review_id)
            if result.get("status") == "already_running":
                st.info("Generation already running.")
            else:
                st.session_state.poll_generation = True
                st.session_state.review_data = None
                st.rerun()
        except Exception as e:
            st.error(str(e))

with action_cols[1]:
    if st.button("＋ Column", use_container_width=True):
        st.session_state.show_add_column = not st.session_state.show_add_column
        st.session_state.editing_col_index = None

with action_cols[2]:
    if st.button("📂 Add Docs", use_container_width=True):
        st.session_state.show_add_docs = not st.session_state.show_add_docs

with action_cols[3]:
    if st.button("💬 Chat", use_container_width=True):
        st.session_state.show_chat = not st.session_state.show_chat
        if st.session_state.show_chat:
            try:
                st.session_state.chat_history = api.list_chats(review_id)
            except Exception:
                pass

with action_cols[4]:
    if st.button("📥 Export", use_container_width=True):
        try:
            xlsx_bytes = api.download_excel(review_id)
            st.download_button(
                label="💾 Download Excel",
                data=xlsx_bytes,
                file_name=f"{title}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="dl_excel",
            )
        except Exception as e:
            st.error(f"Export failed: {e}")

with action_cols[5]:
    if st.button("🔄 Refresh", use_container_width=True):
        st.session_state.review_data = None
        st.rerun()

st.markdown("---")

# ---------------------------------------------------------------------------
# Add Column panel
# ---------------------------------------------------------------------------

if st.session_state.show_add_column:
    with st.expander("＋ Add / Edit Column", expanded=True):
        cc1, cc2 = st.columns([2, 1])
        with cc1:
            col_name_input = st.text_input("Column name", value=st.session_state.col_name, key="col_name_input")
        with cc2:
            fmt_input = st.selectbox("Format", FORMAT_OPTIONS,
                                      index=FORMAT_OPTIONS.index(st.session_state.col_format)
                                      if st.session_state.col_format in FORMAT_OPTIONS else 0,
                                      key="fmt_input")

        tags_input = ""
        if fmt_input == "tag":
            tags_input = st.text_input(
                "Tags (comma-separated)", value=st.session_state.col_tags_raw, key="tags_input",
                help="e.g. Favorable, Needs Review, Unfavorable"
            )

        prompt_input = st.text_area(
            "Extraction prompt",
            value=st.session_state.col_prompt,
            height=120,
            key="col_prompt_input",
            help="Describe what the AI should extract from each document for this column.",
        )

        pg_col1, pg_col2 = st.columns([1, 3])
        with pg_col1:
            if st.button("🤖 AI Generate Prompt", use_container_width=True):
                if col_name_input.strip():
                    with st.spinner("Generating prompt…"):
                        try:
                            tags = [t.strip() for t in tags_input.split(",") if t.strip()] if fmt_input == "tag" else []
                            generated = api.generate_column_prompt(
                                title=col_name_input.strip(),
                                fmt=fmt_input,
                                tags=tags,
                            )
                            st.session_state.col_prompt = generated
                            st.rerun()
                        except Exception as e:
                            st.error(str(e))
                else:
                    st.warning("Enter a column name first.")

        sa1, sa2 = st.columns(2)
        if sa1.button("✓ Save Column", type="primary", use_container_width=True):
            if not col_name_input.strip():
                st.error("Column name is required.")
            elif not prompt_input.strip():
                st.error("Extraction prompt is required.")
            else:
                tags = [t.strip() for t in tags_input.split(",") if t.strip()] if fmt_input == "tag" else []
                next_index = max((c["index"] for c in columns), default=-1) + 1
                new_col = {
                    "index": next_index,
                    "name": col_name_input.strip(),
                    "prompt": prompt_input.strip(),
                    "format": fmt_input,
                }
                if tags:
                    new_col["tags"] = tags

                updated_cols = columns + [new_col]
                try:
                    api.update_review(review_id, columns_config=updated_cols)
                    st.session_state.show_add_column = False
                    st.session_state.col_name = ""
                    st.session_state.col_prompt = ""
                    st.session_state.col_format = "text"
                    st.session_state.col_tags_raw = ""
                    st.session_state.review_data = None
                    st.rerun()
                except Exception as e:
                    st.error(str(e))

        if sa2.button("✗ Cancel", use_container_width=True):
            st.session_state.show_add_column = False
            st.rerun()

# ---------------------------------------------------------------------------
# Add Documents panel
# ---------------------------------------------------------------------------

if st.session_state.show_add_docs:
    with st.expander("📂 Add Documents to Review", expanded=True):
        existing_ids = {d["id"] for d in documents}

        all_docs_list = []
        try:
            all_docs_list = api.list_documents()
        except Exception:
            pass

        available = [d for d in all_docs_list if d["id"] not in existing_ids]

        if available:
            doc_labels = {f"{d['filename']} ({d['file_type'].upper()})": d["id"] for d in available}
            to_add_labels = st.multiselect("Select documents to add", list(doc_labels.keys()))
            to_add_ids = [doc_labels[l] for l in to_add_labels]
        else:
            st.info("No additional documents available.")
            to_add_ids = []

        uploaded_new = st.file_uploader("Or upload new documents", type=["pdf", "docx"], accept_multiple_files=True, key="add_docs_upload")

        aa1, aa2 = st.columns(2)
        if aa1.button("✓ Add to Review", type="primary", use_container_width=True):
            newly_ids = []
            for uf in (uploaded_new or []):
                try:
                    doc = api.upload_document(uf.name, uf.read())
                    newly_ids.append(doc["id"])
                except Exception as e:
                    st.warning(f"Upload failed: {e}")

            all_new_ids = to_add_ids + newly_ids
            if all_new_ids:
                new_doc_ids = [d["id"] for d in documents] + all_new_ids
                try:
                    api.update_review(review_id, document_ids=new_doc_ids)
                    st.session_state.show_add_docs = False
                    st.session_state.review_data = None
                    st.rerun()
                except Exception as e:
                    st.error(str(e))
            else:
                st.session_state.show_add_docs = False

        if aa2.button("✗ Cancel", use_container_width=True):
            st.session_state.show_add_docs = False
            st.rerun()

# ---------------------------------------------------------------------------
# Main grid
# ---------------------------------------------------------------------------

if not documents:
    st.info("No documents added yet. Click **📂 Add Docs** to add documents to this review.")
elif not columns:
    st.info("No columns configured yet. Click **＋ Column** to add extraction fields.")
else:
    st.subheader("Extraction Grid")

    # Column management buttons (edit/delete per column)
    with st.expander("Manage Columns", expanded=False):
        for col in columns:
            cm1, cm2, cm3 = st.columns([3, 1, 1])
            cm1.markdown(f"**{col['name']}** `{col.get('format', 'text')}`")
            if cm2.button("Edit", key=f"edit_col_{col['index']}", use_container_width=True):
                st.session_state.show_add_column = True
                st.session_state.editing_col_index = col["index"]
                st.session_state.col_name = col["name"]
                st.session_state.col_prompt = col.get("prompt", "")
                st.session_state.col_format = col.get("format", "text")
                st.session_state.col_tags_raw = ", ".join(col.get("tags") or [])
                st.rerun()
            if cm3.button("🗑️ Delete", key=f"del_col_{col['index']}", use_container_width=True):
                updated_cols = [c for c in columns if c["index"] != col["index"]]
                try:
                    api.update_review(review_id, columns_config=updated_cols)
                    st.session_state.review_data = None
                    st.rerun()
                except Exception as e:
                    st.error(str(e))

    # Build DataFrame for display
    rows = []
    for doc in documents:
        row = {"Document": doc["filename"]}
        for col in columns:
            cell = cell_map.get((doc["id"], col["index"]))
            row[col["name"]] = _cell_display(cell)
        rows.append(row)

    df = pd.DataFrame(rows)
    st.dataframe(df, use_container_width=True, hide_index=True, height=min(600, 80 + len(documents) * 38))

    # ---------------------------------------------------------------------------
    # Cell Inspector
    # ---------------------------------------------------------------------------
    st.markdown("---")
    st.subheader("🔍 Cell Inspector")
    st.caption("Select a document and column to inspect the full extracted content, reasoning, and citations.")

    ins_col1, ins_col2 = st.columns(2)
    doc_options_map = {d["filename"]: d["id"] for d in documents}
    selected_doc_name = ins_col1.selectbox("Document", list(doc_options_map.keys()), key="inspector_doc")
    selected_col_name = ins_col2.selectbox("Column", [c["name"] for c in columns], key="inspector_col")

    if selected_doc_name and selected_col_name:
        sel_doc_id = doc_options_map[selected_doc_name]
        sel_col = next((c for c in columns if c["name"] == selected_col_name), None)
        sel_cell = cell_map.get((sel_doc_id, sel_col["index"])) if sel_col else None

        with st.container(border=True):
            if sel_cell is None or sel_cell.get("status") == "pending":
                st.markdown("*Cell not yet generated.*")
            elif sel_cell.get("status") == "generating":
                st.markdown("⏳ *Generating…*")
            elif sel_cell.get("status") == "error":
                st.error("❌ Generation failed for this cell.")
            else:
                content = sel_cell.get("content") or {}
                flag = content.get("flag", "grey")
                summary_raw = content.get("summary") or ""
                reasoning = content.get("reasoning") or ""

                # Flag badge
                flag_colors_css = {
                    "green": "#065F46", "yellow": "#92400E",
                    "red": "#991B1B", "grey": "#374151"
                }
                flag_bg = FLAG_COLORS.get(flag, FLAG_COLORS["grey"])
                flag_text_color = flag_colors_css.get(flag, "#374151")
                flag_label = {"green": "Favorable", "yellow": "Needs Attention", "red": "Unfavorable", "grey": "Neutral"}.get(flag, flag)
                st.markdown(
                    f'<span style="background:{flag_bg};color:{flag_text_color};padding:2px 10px;border-radius:9999px;font-size:0.8rem;font-weight:600">'
                    f'{FLAG_EMOJI.get(flag, "⚪")} {flag_label}</span>',
                    unsafe_allow_html=True,
                )
                st.markdown("")

                # Summary with citations rendered
                st.markdown("**Summary**")
                processed_summary, citations = parse_citations(summary_raw)
                st.markdown(render_summary_for_display(summary_raw))

                # Citations list
                if citations:
                    st.markdown("**Citations**")
                    for cit in citations:
                        st.markdown(
                            f'<div style="background:#EFF6FF;border-left:3px solid #2563EB;padding:6px 12px;margin:4px 0;border-radius:4px;font-size:0.85rem">'
                            f'<strong>Page {cit["page"]}</strong> — <em>"{cit["quote"]}"</em>'
                            f'</div>',
                            unsafe_allow_html=True,
                        )

                # Reasoning
                if reasoning:
                    with st.expander("Reasoning"):
                        st.markdown(reasoning)

                # Regenerate
                if st.button("↺ Regenerate this cell", key=f"regen_{sel_doc_id}_{sel_col['index']}"):
                    with st.spinner("Regenerating…"):
                        try:
                            api.regenerate_cell(review_id, sel_doc_id, sel_col["index"])
                            st.session_state.review_data = None
                            st.rerun()
                        except Exception as e:
                            st.error(str(e))

    # Document management
    st.markdown("---")
    with st.expander("Manage Documents in Review", expanded=False):
        for doc in documents:
            dm1, dm2, dm3 = st.columns([4, 1, 1])
            dm1.markdown(f"📄 **{doc['filename']}** `{doc.get('file_type', '').upper()}`")
            if dm2.button("Clear", key=f"clear_doc_{doc['id']}", use_container_width=True, help="Reset all cells for this doc to pending"):
                try:
                    api.clear_cells(review_id, [doc["id"]])
                    st.session_state.review_data = None
                    st.rerun()
                except Exception as e:
                    st.error(str(e))
            if dm3.button("Remove", key=f"rem_doc_{doc['id']}", use_container_width=True):
                new_ids = [d["id"] for d in documents if d["id"] != doc["id"]]
                try:
                    api.update_review(review_id, document_ids=new_ids)
                    st.session_state.review_data = None
                    st.rerun()
                except Exception as e:
                    st.error(str(e))

# ---------------------------------------------------------------------------
# Chat Panel
# ---------------------------------------------------------------------------

if st.session_state.show_chat:
    st.markdown("---")
    st.subheader("💬 Review Chat")

    # Chat history sidebar selector
    chat_col, main_chat_col = st.columns([1, 3])

    with chat_col:
        st.markdown("**Chat History**")
        if st.button("＋ New chat", key="new_chat_btn", use_container_width=True):
            st.session_state.chat_messages = []
            st.session_state.current_chat_id = None
            st.session_state.selected_chat_id_history = None

        chat_history = st.session_state.chat_history or []
        for ch in chat_history:
            label = ch.get("title") or f"Chat {ch['id'][:8]}…"
            is_selected = ch["id"] == st.session_state.current_chat_id
            btn_type = "primary" if is_selected else "secondary"
            bc1, bc2 = st.columns([4, 1])
            if bc1.button(label, key=f"hist_{ch['id']}", use_container_width=True, type=btn_type):
                # Load this chat's messages
                try:
                    raw_msgs = api.get_messages(review_id, ch["id"])
                    st.session_state.chat_messages = [
                        {"role": m["role"], "content": m["content"] if isinstance(m["content"], str) else ""}
                        for m in raw_msgs
                    ]
                    st.session_state.current_chat_id = ch["id"]
                    st.rerun()
                except Exception as e:
                    st.error(str(e))
            if bc2.button("🗑️", key=f"del_chat_{ch['id']}", help="Delete chat"):
                try:
                    api.delete_chat(review_id, ch["id"])
                    st.session_state.chat_history = api.list_chats(review_id)
                    if st.session_state.current_chat_id == ch["id"]:
                        st.session_state.chat_messages = []
                        st.session_state.current_chat_id = None
                    st.rerun()
                except Exception as e:
                    st.error(str(e))

    with main_chat_col:
        # Display chat messages
        for msg in st.session_state.chat_messages:
            role = msg.get("role", "user")
            content = msg.get("content") or ""
            if not isinstance(content, str):
                continue
            with st.chat_message(role):
                # Strip <CITATIONS>…</CITATIONS> block for display
                import re
                display_content = re.sub(r"<CITATIONS>[\s\S]*?</CITATIONS>", "", content).strip()
                st.markdown(display_content)

        # Chat input
        user_input = st.chat_input("Ask a question about this review…", key="chat_input")
        if user_input:
            # Append user message to display
            st.session_state.chat_messages.append({"role": "user", "content": user_input})
            with st.chat_message("user"):
                st.markdown(user_input)

            # Build messages for API (text content only)
            api_messages = [
                {"role": m["role"], "content": m["content"]}
                for m in st.session_state.chat_messages
                if isinstance(m.get("content"), str)
            ]

            # Stream response
            with st.chat_message("assistant"):
                placeholder = st.empty()
                full_text = ""
                new_chat_id = st.session_state.current_chat_id
                new_title = None

                try:
                    for event in api.stream_chat(
                        review_id,
                        api_messages,
                        chat_id=st.session_state.current_chat_id,
                    ):
                        etype = event.get("type")
                        if etype == "text_delta":
                            full_text += event.get("text", "")
                            import re as _re
                            display = _re.sub(r"<CITATIONS>[\s\S]*?</CITATIONS>", "", full_text).strip()
                            placeholder.markdown(display + "▌")
                        elif etype == "chat_id":
                            new_chat_id = event.get("chatId")
                        elif etype == "chat_title":
                            new_title = event.get("title")
                        elif etype == "tool_call":
                            placeholder.markdown(f"*🔧 Reading table cells…*")
                        elif etype == "error":
                            st.error(event.get("message", "Error"))

                    import re as _re
                    display_final = _re.sub(r"<CITATIONS>[\s\S]*?</CITATIONS>", "", full_text).strip()
                    placeholder.markdown(display_final)

                except Exception as e:
                    st.error(f"Chat error: {e}")
                    full_text = f"*Error: {e}*"

            st.session_state.chat_messages.append({"role": "assistant", "content": full_text})
            st.session_state.current_chat_id = new_chat_id

            # Refresh chat history
            if new_chat_id:
                try:
                    st.session_state.chat_history = api.list_chats(review_id)
                except Exception:
                    pass

            st.rerun()
