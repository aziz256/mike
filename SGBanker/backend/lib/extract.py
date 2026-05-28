"""
Text extraction from PDF and DOCX files.

PDF  → page-aware markdown using PyMuPDF (fitz)
DOCX → markdown using python-docx
"""

from __future__ import annotations

from pathlib import Path


def extract_pdf_markdown(file_path: str) -> str:
    """Extract text from PDF as page-aware markdown."""
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(file_path)
        pages: list[str] = []
        for page_num in range(len(doc)):
            page = doc[page_num]
            text = page.get_text("text").strip()
            if text:
                pages.append(f"## Page {page_num + 1}\n\n{text}")
        doc.close()
        return "\n\n".join(pages)
    except Exception as e:
        print(f"[extract] PDF extraction failed for {file_path}: {e}")
        return ""


def extract_docx_markdown(file_path: str) -> str:
    """Extract text from DOCX as simple markdown."""
    try:
        from docx import Document
        from docx.oxml.ns import qn

        doc = Document(file_path)
        lines: list[str] = []
        page_num = 1
        lines.append(f"## Page {page_num}")

        for para in doc.paragraphs:
            text = para.text.strip()
            if not text:
                continue
            style = para.style.name if para.style else ""
            if style.startswith("Heading 1"):
                lines.append(f"# {text}")
            elif style.startswith("Heading 2"):
                lines.append(f"## {text}")
            elif style.startswith("Heading 3"):
                lines.append(f"### {text}")
            elif style.startswith("List"):
                lines.append(f"- {text}")
            else:
                lines.append(text)

            # Detect page breaks in run XML
            for run in para.runs:
                xml = run._r.xml if hasattr(run._r, "xml") else ""
                if "lastRenderedPageBreak" in xml or "pageBreak" in xml:
                    page_num += 1
                    lines.append(f"\n## Page {page_num}")

        return "\n\n".join(lines)
    except Exception as e:
        print(f"[extract] DOCX extraction failed for {file_path}: {e}")
        return ""


def extract_document_markdown(file_path: str, file_type: str) -> str:
    """Dispatch to the correct extractor based on file type."""
    ft = (file_type or "").lower()
    if ft == "pdf":
        return extract_pdf_markdown(file_path)
    elif ft in ("docx", "doc"):
        return extract_docx_markdown(file_path)
    return ""
