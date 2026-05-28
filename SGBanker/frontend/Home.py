"""
SGBanker — Home page.
Run with: streamlit run Home.py  (from SGBanker/frontend/)
"""

import streamlit as st

st.set_page_config(
    page_title="SGBanker",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("📊 SGBanker")
st.subheader("AI-powered document extraction — spreadsheet style")

st.markdown(
    """
    Extract structured data from hundreds of documents in parallel.  
    Every cell is verifiably cited back to a page and a quote.

    ---
    """
)

col1, col2 = st.columns(2)

with col1:
    st.markdown("### 🗂️ Tabular Reviews")
    st.markdown(
        "Create spreadsheet-style extraction grids across your document set.  \n"
        "Define columns, run AI extraction, inspect citations, export to Excel."
    )
    if st.button("Open Tabular Reviews →", use_container_width=True, type="primary"):
        st.switch_page("pages/1_Tabular_Reviews.py")

with col2:
    st.markdown("### 💬 Review Chat")
    st.markdown(
        "Open any review and chat with an AI assistant that has access to your entire table.  \n"
        "Ask cross-document questions — the AI cites specific cells."
    )
    st.info("Accessible from any open review's Chat panel.")

st.markdown("---")
st.markdown(
    "<small>Backend must be running on port 8000 — see README for setup.</small>",
    unsafe_allow_html=True,
)
