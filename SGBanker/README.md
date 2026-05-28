# SGBanker — Tabular Review Tool

Spreadsheet-style AI extraction across hundreds of documents in parallel.  
Every cell is verifiably cited back to a page and a quote.

**Stack:** Python · FastAPI · Streamlit · Azure OpenAI

---

## Quick Start

### 1. Configure Azure OpenAI

```bash
cp backend/.env.example backend/.env
# Edit backend/.env and fill in your Azure OpenAI credentials
```

### 2. Install backend dependencies

```bash
cd backend
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Run the backend

```bash
# from SGBanker/backend/
uvicorn main:app --reload --port 8000
```

### 4. Install frontend dependencies

```bash
cd frontend
pip install -r requirements.txt
```

### 5. Run the frontend

```bash
# from SGBanker/frontend/
streamlit run Home.py
```

Open http://localhost:8501 in your browser.

---

## Project Structure

```
SGBanker/
├── data/
│   ├── uploads/          ← uploaded PDF / DOCX files
│   └── reviews/          ← one folder per review (JSON + chat history)
├── backend/
│   ├── main.py           ← FastAPI app entry point
│   ├── .env              ← Azure OpenAI credentials (git-ignored)
│   ├── routers/
│   │   ├── tabular.py    ← all tabular review routes
│   │   └── documents.py  ← file upload / management
│   └── lib/
│       ├── db.py         ← JSON-file "database" layer
│       ├── llm.py        ← Azure OpenAI wrapper
│       ├── extract.py    ← PDF / DOCX → page-aware markdown
│       ├── workflows.py  ← built-in column templates
│       └── column_formats.py  ← format prompt suffixes
└── frontend/
    ├── Home.py           ← landing page
    ├── pages/
    │   ├── 1_Tabular_Reviews.py  ← review list & creation
    │   └── 2_Review_Detail.py    ← grid + chat + export
    └── lib/
        ├── api.py          ← API call wrappers
        └── citation_utils.py ← citation parsing helpers
```

## Features

- **Parallel extraction** — all documents processed simultaneously
- **Format-constrained columns** — text, yes/no, date, monetary amount, percentage, currency, tags, bulleted list
- **Inline citations** — every claim is `[[page:N||quote:…]]` linked
- **Cell inspector** — full summary + reasoning + citations in sidebar
- **AI prompt generation** — auto-drafts extraction prompts from column name
- **Built-in workflow templates** — NDA, Loan Agreement, Employment Contract, etc.
- **Agentic chat** — ask questions across the entire table; LLM calls `read_table_cells` tool on demand
- **Excel export** — one-click `.xlsx` download
- **Persistent history** — all reviews, cells, and chat threads saved to disk
