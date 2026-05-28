"""
Tabular Reviews — list page.
Create, rename, delete reviews. Navigate into a review.
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).parent.parent))
from lib import api

st.set_page_config(page_title="Tabular Reviews — SGBanker", page_icon="🗂️", layout="wide")
st.title("🗂️ Tabular Reviews")

# ---------------------------------------------------------------------------
# Session state helpers
# ---------------------------------------------------------------------------

def _init():
    defaults = {
        "reviews": None,
        "all_docs": None,
        "workflows": None,
        "show_create_modal": False,
        "renaming_id": None,
        "rename_value": "",
        "delete_confirm_id": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

_init()


def _reload():
    st.session_state.reviews = None
    st.session_state.all_docs = None


def _load():
    if st.session_state.reviews is None:
        try:
            st.session_state.reviews = api.list_reviews()
        except Exception as e:
            st.error(f"Cannot reach backend: {e}")
            st.session_state.reviews = []
    if st.session_state.all_docs is None:
        try:
            st.session_state.all_docs = api.list_documents()
        except Exception:
            st.session_state.all_docs = []
    if st.session_state.workflows is None:
        try:
            st.session_state.workflows = api.list_workflows()
        except Exception:
            st.session_state.workflows = []


_load()
reviews: list[dict] = st.session_state.reviews or []
all_docs: list[dict] = st.session_state.all_docs or []
workflows: list[dict] = st.session_state.workflows or []

# ---------------------------------------------------------------------------
# Top bar
# ---------------------------------------------------------------------------

col_title, col_btn = st.columns([5, 1])
with col_btn:
    if st.button("＋ New Review", use_container_width=True, type="primary"):
        st.session_state.show_create_modal = True

st.markdown("---")

# ---------------------------------------------------------------------------
# Create review dialog
# ---------------------------------------------------------------------------

if st.session_state.show_create_modal:
    with st.form("create_review_form", clear_on_submit=False):
        st.subheader("Create New Tabular Review")

        new_title = st.text_input("Review title", placeholder="e.g. NDA Review Q2 2026")

        # Workflow template selector
        workflow_options = ["(no template — start blank)"] + [w["title"] for w in workflows]
        selected_workflow_label = st.selectbox("Start from workflow template (optional)", workflow_options)
        selected_workflow = None
        if selected_workflow_label != "(no template — start blank)":
            selected_workflow = next((w for w in workflows if w["title"] == selected_workflow_label), None)

        # Document selector
        if all_docs:
            doc_options = {f"{d['filename']} ({d['file_type'].upper()})": d["id"] for d in all_docs}
            selected_doc_labels = st.multiselect(
                "Select documents to include",
                options=list(doc_options.keys()),
                help="You can add more documents later from the review detail page.",
            )
            selected_doc_ids = [doc_options[label] for label in selected_doc_labels]
        else:
            st.info("No documents uploaded yet. You can add documents after creating the review.")
            selected_doc_ids = []

        # File upload directly in creation dialog
        uploaded_files = st.file_uploader(
            "Or upload new documents now",
            type=["pdf", "docx"],
            accept_multiple_files=True,
            key="create_upload",
        )

        col_submit, col_cancel = st.columns(2)
        submitted = col_submit.form_submit_button("Create Review", type="primary", use_container_width=True)
        cancelled = col_cancel.form_submit_button("Cancel", use_container_width=True)

        if cancelled:
            st.session_state.show_create_modal = False
            st.rerun()

        if submitted:
            if not new_title.strip():
                st.error("Please enter a review title.")
            else:
                with st.spinner("Creating review…"):
                    # Upload any new files first
                    newly_uploaded_ids = []
                    for uf in (uploaded_files or []):
                        try:
                            doc = api.upload_document(uf.name, uf.read())
                            newly_uploaded_ids.append(doc["id"])
                        except Exception as e:
                            st.warning(f"Upload failed for {uf.name}: {e}")

                    all_doc_ids = selected_doc_ids + newly_uploaded_ids
                    columns_config = selected_workflow["columns_config"] if selected_workflow else []
                    workflow_id = selected_workflow["id"] if selected_workflow else None

                    try:
                        review = api.create_review(
                            title=new_title.strip(),
                            document_ids=all_doc_ids,
                            columns_config=columns_config,
                            workflow_id=workflow_id,
                        )
                        st.session_state.show_create_modal = False
                        _reload()
                        st.success(f"Review '{review['title']}' created!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Failed to create review: {e}")

# ---------------------------------------------------------------------------
# Review list
# ---------------------------------------------------------------------------

if not reviews:
    st.info("No reviews yet. Click **＋ New Review** to create your first one.")
else:
    # Column widths
    HDR = ["", "Title", "Documents", "Columns", "Created", "Actions"]
    h_cols = st.columns([0.3, 3.5, 1, 1, 1.5, 2])
    for col, label in zip(h_cols, HDR):
        col.markdown(f"**{label}**")
    st.markdown("---")

    for review in reviews:
        rid = review["id"]
        is_generating = review.get("generating", False)

        c0, c1, c2, c3, c4, c5 = st.columns([0.3, 3.5, 1, 1, 1.5, 2])

        # Status icon
        with c0:
            if is_generating:
                st.markdown("⏳")
            else:
                st.markdown("📋")

        # Title / rename
        with c1:
            if st.session_state.renaming_id == rid:
                new_name = st.text_input(
                    "Rename",
                    value=st.session_state.rename_value,
                    key=f"rename_input_{rid}",
                    label_visibility="collapsed",
                )
                rc1, rc2 = st.columns(2)
                if rc1.button("✓ Save", key=f"rename_save_{rid}", use_container_width=True):
                    try:
                        api.update_review(rid, title=new_name.strip())
                        st.session_state.renaming_id = None
                        _reload()
                        st.rerun()
                    except Exception as e:
                        st.error(str(e))
                if rc2.button("✗ Cancel", key=f"rename_cancel_{rid}", use_container_width=True):
                    st.session_state.renaming_id = None
                    st.rerun()
            else:
                if st.button(
                    review.get("title") or "Untitled Review",
                    key=f"open_{rid}",
                    use_container_width=True,
                    help="Click to open review",
                ):
                    st.session_state["active_review_id"] = rid
                    st.switch_page("pages/2_Review_Detail.py")

        with c2:
            st.markdown(str(review.get("document_count", 0)))

        with c3:
            cols_config = review.get("columns_config") or []
            st.markdown(str(len(cols_config)))

        with c4:
            created = review.get("created_at", "")[:10]
            st.markdown(created)

        with c5:
            a1, a2, a3 = st.columns(3)
            if a1.button("Open", key=f"open_btn_{rid}", use_container_width=True, type="primary"):
                st.session_state["active_review_id"] = rid
                st.switch_page("pages/2_Review_Detail.py")
            if a2.button("✏️", key=f"ren_{rid}", use_container_width=True, help="Rename"):
                st.session_state.renaming_id = rid
                st.session_state.rename_value = review.get("title") or ""
                st.rerun()
            if a3.button("🗑️", key=f"del_{rid}", use_container_width=True, help="Delete"):
                st.session_state.delete_confirm_id = rid
                st.rerun()

        # Delete confirmation
        if st.session_state.delete_confirm_id == rid:
            st.warning(f"Delete **{review.get('title')}**? This cannot be undone.")
            dc1, dc2, _ = st.columns([1, 1, 3])
            if dc1.button("Yes, delete", key=f"del_confirm_{rid}", type="primary", use_container_width=True):
                try:
                    api.delete_review(rid)
                    st.session_state.delete_confirm_id = None
                    _reload()
                    st.rerun()
                except Exception as e:
                    st.error(str(e))
            if dc2.button("Cancel", key=f"del_cancel_{rid}", use_container_width=True):
                st.session_state.delete_confirm_id = None
                st.rerun()

        st.divider()

# ---------------------------------------------------------------------------
# Refresh button
# ---------------------------------------------------------------------------

if st.button("🔄 Refresh list"):
    _reload()
    st.rerun()
