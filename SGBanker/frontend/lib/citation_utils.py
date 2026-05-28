"""
Citation parsing utilities.
Parses [[page:N||quote:...]] inline citation markers embedded in cell summaries.
"""

from __future__ import annotations

import re

# Matches [[page:N||quote:text]] or [[page:N||text]]
PAGE_CITATION_RE = re.compile(
    r"\[\[page:(\d+)\|\|(?:quote:)?((?:[^\[\]]|\[[^\]]*\])+)\]\]"
)

# Matches [[Yes]], [[No]], [[USD]], [[tag name]], etc.
PILL_RE = re.compile(r"\[\[([^\]]+)\]\]")


def parse_citations(text: str) -> tuple[str, list[dict]]:
    """
    Replace [[page:N||quote:...]] with (citation-N) placeholders.
    Returns (processed_text, list of {index, page, quote}).
    """
    citations: list[dict] = []

    def replace(m: re.Match) -> str:
        idx = len(citations)
        citations.append({
            "index": idx,
            "page": int(m.group(1)),
            "quote": m.group(2).strip(),
        })
        return f"(citation-{idx})"

    processed = PAGE_CITATION_RE.sub(replace, text)
    return processed, citations


def strip_citations(text: str) -> str:
    """Remove all [[page:N||quote:...]] markers, leaving clean text."""
    text = PAGE_CITATION_RE.sub("", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def extract_pills(text: str) -> list[str]:
    """Extract [[value]] pill strings from text."""
    return PILL_RE.findall(text)


def render_summary_for_display(text: str) -> str:
    """
    Convert summary text for Streamlit display:
    - Replace [[page:N||quote:...]] with superscript-style footnote markers
    - Render [[pill]] values as plain text
    """
    text = PAGE_CITATION_RE.sub(lambda m: f"^[p.{m.group(1)}]^", text)
    text = PILL_RE.sub(r"**\1**", text)
    return text
