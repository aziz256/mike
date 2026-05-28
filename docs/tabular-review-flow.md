# Tabular Review — End-to-End Flow

> **Spreadsheet-style extraction across hundreds of documents in parallel.**  
> Every cell is verifiably cited back to a page and a quote, with no hallucinated answers or dead links.

---

## Table of Contents

1. [Overview](#overview)
2. [Database Schema](#database-schema)
3. [Phase 1 — Creating a Review](#phase-1--creating-a-review)
4. [Phase 2 — Configuring Columns](#phase-2--configuring-columns)
5. [Phase 3 — Generating Cells (The Extraction Engine)](#phase-3--generating-cells-the-extraction-engine)
6. [Phase 4 — Citations & Verifiability](#phase-4--citations--verifiability)
7. [Phase 5 — The Tabular Chat](#phase-5--the-tabular-chat)
8. [Phase 6 — Export](#phase-6--export)
9. [Access Control & Sharing](#access-control--sharing)
10. [API Routes Reference](#api-routes-reference)
11. [Key Files](#key-files)

---

## Overview

A **Tabular Review** is a structured extraction grid where:

- **Rows** = documents (PDFs or DOCX files)
- **Columns** = user-defined questions / extraction fields
- **Cells** = LLM-generated answers, each carrying a **flag** (green / yellow / red / grey), a **summary** value, and a **reasoning** field

Every factual claim in a cell's `summary` is followed by an inline citation in the form `[[page:N||quote:verbatim excerpt]]` so the user can verify the exact page and passage that was used.

```
                ┌──────────────────────────────────────────────────────────┐
                │                  Tabular Review UI                        │
                │   Rows = Documents   ×   Cols = Extraction Questions      │
                │                                                            │
                │  Doc A  │ Governing Law │ Term   │ Termination │  …       │
                │  Doc B  │ English Law   │ 3 yrs  │ 30-day notice│  …      │
                │  Doc C  │    …          │  …     │    …        │  …       │
                └──────────────────────────────────────────────────────────┘
```

---

## Database Schema

Four Postgres tables (Supabase) back the feature. All direct client access is **revoked**; only the backend service role touches these tables.

### `tabular_reviews`
| Column | Type | Description |
|---|---|---|
| `id` | `uuid` | Primary key |
| `user_id` | `text` | Owner (auth user ID) |
| `project_id` | `uuid` | Optional — links to a project |
| `workflow_id` | `uuid` | Optional — seeded from a workflow template |
| `title` | `text` | Display name |
| `columns_config` | `jsonb` | Ordered array of `{ index, name, prompt, format?, tags? }` |
| `document_ids` | `jsonb` | Explicit ordered list of document UUIDs |
| `shared_with` | `jsonb` | Array of e-mail strings for direct sharing |
| `created_at` / `updated_at` | `timestamptz` | Timestamps |

### `tabular_cells`
| Column | Type | Description |
|---|---|---|
| `id` | `uuid` | Primary key |
| `review_id` | `uuid` | FK → `tabular_reviews` |
| `document_id` | `uuid` | FK → `documents` |
| `column_index` | `integer` | Matches `columns_config[].index` |
| `content` | `text` | JSON blob `{ summary, flag, reasoning }` |
| `status` | `text` | `pending` → `generating` → `done` \| `error` |

### `tabular_review_chats` / `tabular_review_chat_messages`
Stores multi-turn agentic conversations anchored to a review. Each message has a `role` (`user`/`assistant`), a `content` jsonb (event stream), and optional `annotations` jsonb (tabular citations).

---

## Phase 1 — Creating a Review

**Frontend entry point:** `frontend/src/app/(pages)/tabular-reviews/page.tsx`  
**Modal:** `frontend/src/app/components/tabular/AddNewTRModal.tsx`

### Steps the user takes

1. Click **"New Review"** on the Tabular Reviews list page.
2. The `AddNewTRModal` opens and offers:
   - A **title** field.
   - An optional **workflow template** selector (built-in + custom). Selecting one pre-populates `columns_config`.
   - A **document picker**: either standalone documents or from a project, with folder-expand support via `FileDirectory`.
   - File **drag-and-drop / upload** directly into the modal.
3. On submit the frontend calls `createTabularReview()` → `POST /tabular-review`.

### Backend — `POST /tabular-review`

```
POST /tabular-review
Body: { title, document_ids[], columns_config[], workflow_id?, project_id? }
```

1. **Access check**: if `project_id` is supplied, `checkProjectAccess` verifies the user belongs to that project.
2. **Document filtering**: `filterAccessibleDocumentIds` removes any doc IDs the user cannot access.
3. **Insert** a `tabular_reviews` row.
4. **Insert** one `tabular_cells` row per `(document, column)` pair with `status = "pending"`.
5. Returns the created review object `201 Created`.

---

## Phase 2 — Configuring Columns

**Frontend:** `TRView` (`TabularReviewView.tsx`) + `AddColumnModal.tsx` + `TREditColumnMenu.tsx`

### Column anatomy

Each column is defined by:
```ts
{
  index: number,       // stable ID (never reused)
  name: string,        // header label
  prompt: string,      // extraction instruction sent to the LLM
  format?: ColumnFormat, // controls output shape (see below)
  tags?: string[]      // only for "tag" format
}
```

### Column formats

| Format | LLM output constraint |
|---|---|
| `text` | Free-form prose |
| `bulleted_list` | Markdown bullet list only |
| `number` | Single number, no units |
| `percentage` | Single `42%` value |
| `monetary_amount` | Currency symbol + amount, e.g. `$1,234.56` |
| `currency` | Currency code(s) wrapped in `[[USD]]` |
| `yes_no` | `[[Yes]]` or `[[No]]` + mandatory inline citation |
| `date` | `DD Month YYYY` or range |
| `tag` | Exactly one tag from a user-defined list |

The `formatPromptSuffix()` function in `tabular.ts` appends precise format instructions to every column prompt before it reaches the LLM.

### AI-assisted prompt generation

Users can click **"Generate prompt"**. The frontend calls:

```
POST /tabular-review/prompt
Body: { title, format, documentName?, tags? }
```

The backend sends the column title + format hint to the LLM (using the user's configured `title_model`) and returns a ready-to-use extraction prompt. The LLM is instructed to focus purely on *what* to extract, never on *how* to format it (formatting is injected separately via `formatPromptSuffix`).

### Built-in column presets (`columnPresets.ts`)

When the user types a column name, the frontend pattern-matches it against `PROMPT_PRESETS` (e.g. "Governing Law", "Effective Date", "Termination", "Change of Control", etc.) and auto-fills both the prompt and the format.

---

## Phase 3 — Generating Cells (The Extraction Engine)

**Frontend trigger:** The **"Generate"** button in `TRView` calls `streamTabularGeneration()`.  
**Backend route:** `POST /tabular-review/:reviewId/generate`

### Parallelism

All documents are processed **simultaneously** via `Promise.all(docs.map(...))`. Each document goes through an independent pipeline:

```
Document
  │
  ▼
1. Load active version  (documentVersions.ts → loadActiveVersion)
  │
  ▼
2. Download binary      (storage.ts → downloadFile)
  │
  ▼
3. Extract text
   ├── PDF  → pdfjs-dist  (extractPdfMarkdown)  → "## Page N\n\ntext…"
   └── DOCX → mammoth     (extractDocxMarkdown) → markdown
  │
  ▼
4. Filter columns to process (skip cells already "done")
  │
  ▼
5. Mark cells "generating" in DB + emit SSE { type: "cell_update", status: "generating" }
  │
  ▼
6. queryTabularAllColumns()  ← single LLM call, streaming one JSON line per column
  │
  ▼
7. Per column result received:
   ├── UPDATE tabular_cells SET content=…, status="done"
   └── emit SSE { type: "cell_update", status: "done", content: { summary, flag, reasoning } }
  │
  ▼
8. Any column the LLM didn't return → status = "error" + SSE
```

### `queryTabularAllColumns` — the core LLM call

This is the performance-critical function (in `tabular.ts`). Instead of one LLM call per cell, it sends **all columns in a single prompt** and streams the response. The LLM outputs one minified JSON line per column as soon as it finishes each one:

```
{"column_index": 0, "summary": "...", "flag": "green", "reasoning": "..."}
{"column_index": 1, "summary": "...", "flag": "yellow", "reasoning": "..."}
…
```

The backend processes each newline in the stream via `onContentDelta`, parses complete JSON lines as they arrive, and immediately persists + broadcasts the result to the client without waiting for the entire document to finish.

**System prompt rules enforced on the LLM:**
- `summary` must contain only the extracted value with inline citations `[[page:N||quote:verbatim excerpt ≤25 words]]` after every factual claim.
- Quotes must be **narrowly scoped** — the exact supporting words only, not the surrounding sentence.
- No long quote shared across multiple claims.
- `reasoning` carries explanation; `summary` carries facts + citations only.
- `flag` = `green` (standard/favorable) | `yellow` (needs attention) | `red` (problematic) | `grey` (neutral/not found).

### Cell-level regeneration

Individual cells can be regenerated via:

```
POST /tabular-review/:reviewId/regenerate-cell
Body: { document_id, column_index }
```

This uses the single-column `queryTabularCell()` path (same citation rules, but a single JSON object response).

### SSE event stream to the client

The generate endpoint sets `Content-Type: text/event-stream` and emits:

```
data: {"type":"cell_update","document_id":"…","column_index":0,"status":"generating","content":null}
data: {"type":"cell_update","document_id":"…","column_index":0,"status":"done","content":{…}}
data: [DONE]
```

The frontend (`streamTabularGeneration`) reads the stream and updates the React state cell-by-cell as results arrive, giving the user a live-filling spreadsheet experience.

---

## Phase 4 — Citations & Verifiability

This is the mechanism that guarantees **no hallucinated or dead links**.

### Inline citation format

Every factual claim in a cell `summary` is followed immediately by:

```
[[page:N||quote:verbatim excerpt ≤25 words]]
```

- `N` = the page number in the source document (extracted from the `## Page N` headings injected by `extractPdfMarkdown`).
- `quote` = a verbatim snippet of ≤ 25 words from that page.

### Frontend parsing — `citation-utils.ts`

```ts
const PAGE_CITATION_RE = /\[\[page:(\d+)\|\|(?:quote:)?((?:[^\[\]]|\[[^\]]*\])+)\]\]/gi;
```

`preprocessCitations(text)` replaces each `[[page:N||quote:…]]` marker with a `§idx§` placeholder and returns an ordered array of `{ page, quote }` objects. The `TabularCell` component then renders these as clickable **superscript badges** that, when clicked:
1. Open the **TRSidePanel** document viewer.
2. Jump to the cited page.
3. Highlight the quoted text.

This creates an unbroken chain: **cell value → exact page → exact words in the source document**.

### Flag colours

Each cell has a coloured dot:
| Colour | Meaning |
|---|---|
| 🟢 Green | Standard / favorable clause |
| 🟡 Yellow | Needs attention |
| 🔴 Red | Problematic / unfavorable |
| ⚪ Grey | Neutral / not found |

### Special-format pills

For `yes_no`, `currency`, and `tag` formats the `summary` contains values wrapped in `[[…]]` (e.g. `[[Yes]]`, `[[USD]]`, `[[NDA]]`). The frontend renders these as styled badge pills (`pillUtils.ts`).

---

## Phase 5 — The Tabular Chat

Once a review is populated, users can open a **chat panel** (`TRChatPanel.tsx`) to ask questions across the entire table.

**Backend route:** `POST /tabular-review/:reviewId/chat`

### How it works

1. On opening the chat, the backend builds a `TabularCellStore` — an in-memory index of all cells keyed by `(column_index, document_id)`.
2. The LLM is given a **system prompt** listing all document names (as `ROW:N`) and column names (as `COL:N`), but **not** the cell content yet.
3. The LLM must call the `read_table_cells` tool (from `TABULAR_TOOLS`) to fetch the cells it needs before answering.
4. The response streams back via SSE using the same `runLLMStream` infrastructure as regular chat.
5. Citations in the chat response use a different format:

```
<CITATIONS>
[
  {"ref": 1, "col_index": 0, "row_index": 2, "quote": "verbatim text from the cell"},
  …
]
</CITATIONS>
```

These are parsed by `parseTabularCitations()` and converted into `tabular_citation` annotations that link back to specific cells in the grid.

### Chat persistence

- Chats are stored in `tabular_review_chats` / `tabular_review_chat_messages`.
- All review members (owner + `shared_with`) see all chats — it's collaborative.
- Only the **chat owner** can delete a chat thread.
- On the first exchange, a 4-6 word title is auto-generated by the LLM (`generateChatTitle`).

---

## Phase 6 — Export

Users can download the entire grid as an **Excel file** via the "Download" button.

**File:** `frontend/src/app/components/tabular/exportToExcel.ts`

### Process

1. Columns are sorted by `index`.
2. For each cell, `formatCellForExport()`:
   - Strips `[[page:N||quote:…]]` citation markers.
   - Strips `[[pill]]` tags (leaving the raw text).
   - Collapses whitespace.
3. An `ExcelJS` workbook is built with a **bold header row** (grey background) and word-wrapped data rows.
4. The file is offered as a browser download named `<review title>.xlsx`.

---

## Access Control & Sharing

Access is enforced **per-request** in the backend via `ensureReviewAccess()`.

### Who can access a review

| Path | Access granted |
|---|---|
| Review creator | Always |
| User in the review's **project** | Via `listAccessibleProjectIds` |
| User whose email is in `shared_with` | Direct standalone share |

### Sharing a review

`PATCH /tabular-review/:reviewId` with `{ shared_with: ["alice@firm.com", "bob@firm.com"] }`.  
Only the **owner** can modify `shared_with`. The backend normalises emails to lowercase, dedupes, and rejects self-shares.

### Ownership-gated actions

Renaming, deleting, changing sharing — the frontend surfaces an `OwnerOnlyModal` for collaborators who attempt these actions.

---

## API Routes Reference

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/tabular-review` | List all accessible reviews (with doc counts) |
| `POST` | `/tabular-review` | Create a new review + seed pending cells |
| `POST` | `/tabular-review/prompt` | AI-generate a column prompt |
| `GET` | `/tabular-review/:id` | Fetch review + cells + documents |
| `GET` | `/tabular-review/:id/people` | List owner + shared members with display names |
| `PATCH` | `/tabular-review/:id` | Update title / columns / documents / sharing |
| `DELETE` | `/tabular-review/:id` | Delete review (owner only) |
| `POST` | `/tabular-review/:id/clear-cells` | Reset cells to pending |
| `POST` | `/tabular-review/:id/regenerate-cell` | Re-run extraction for one cell |
| `POST` | `/tabular-review/:id/generate` | Run full extraction (SSE stream) |
| `GET` | `/tabular-review/:id/chats` | List chat threads |
| `DELETE` | `/tabular-review/:id/chats/:chatId` | Delete a chat thread |
| `GET` | `/tabular-review/:id/chats/:chatId/messages` | Fetch messages for a chat |
| `POST` | `/tabular-review/:id/chat` | Send a message + stream LLM reply (SSE) |

---

## Key Files

### Backend

| File | Role |
|---|---|
| `backend/src/routes/tabular.ts` | All route handlers, LLM extraction functions, PDF/DOCX parsing |
| `backend/src/lib/chatTools.ts` | `runLLMStream`, `TABULAR_TOOLS` (`read_table_cells` tool) |
| `backend/src/lib/documentVersions.ts` | `loadActiveVersion` — resolves which file version to use |
| `backend/src/lib/storage.ts` | `downloadFile` — fetches binary from object storage |
| `backend/src/lib/access.ts` | `ensureReviewAccess`, `filterAccessibleDocumentIds` |
| `backend/src/lib/userSettings.ts` | `getUserModelSettings` — resolves `tabular_model` + API keys |
| `backend/schema.sql` | DB schema for all four tabular tables |

### Frontend

| File | Role |
|---|---|
| `frontend/src/app/(pages)/tabular-reviews/page.tsx` | Reviews list page |
| `frontend/src/app/(pages)/tabular-reviews/[id]/page.tsx` | Detail page shell |
| `frontend/src/app/components/tabular/TabularReviewView.tsx` | Main view: header, table, side panel, chat |
| `frontend/src/app/components/tabular/TRTable.tsx` | Spreadsheet grid with virtual scroll |
| `frontend/src/app/components/tabular/TabularCell.tsx` | Individual cell renderer (markdown, citations, pills, flag) |
| `frontend/src/app/components/tabular/TRSidePanel.tsx` | Document viewer panel (PDF/DOCX preview + citation highlighting) |
| `frontend/src/app/components/tabular/TRChatPanel.tsx` | Agentic chat panel |
| `frontend/src/app/components/tabular/AddNewTRModal.tsx` | Review creation modal (docs + workflow template picker) |
| `frontend/src/app/components/tabular/AddColumnModal.tsx` | Column editor (name, prompt, format, tags, AI prompt gen) |
| `frontend/src/app/components/tabular/citation-utils.ts` | Parses `[[page:N||quote:…]]` markers |
| `frontend/src/app/components/tabular/columnFormat.ts` | Format options metadata |
| `frontend/src/app/components/tabular/columnPresets.ts` | Auto-fill presets for common legal column names |
| `frontend/src/app/components/tabular/exportToExcel.ts` | Excel export via ExcelJS |
| `frontend/src/app/components/tabular/pillUtils.ts` | Pill badge styling (`[[Yes]]`, `[[USD]]`, etc.) |
| `frontend/src/app/lib/mikeApi.ts` | All frontend API call wrappers |

---

## End-to-End Flow Summary

```
User
 │
 ├─1─► Create Review (title + docs + columns/workflow template)
 │         POST /tabular-review  →  tabular_reviews + tabular_cells (pending)
 │
 ├─2─► Configure Columns
 │         PATCH /tabular-review/:id  →  columns_config updated, new cells seeded
 │         POST /tabular-review/prompt  →  AI-generated column prompt
 │
 ├─3─► Generate
 │         POST /tabular-review/:id/generate  (SSE)
 │         │
 │         ├── For each document (parallel):
 │         │     download → extract text (PDF→pdfjs / DOCX→mammoth)
 │         │     → single LLM call for all columns (streaming JSON lines)
 │         │     → parse { summary [[page:N||quote:…]], flag, reasoning }
 │         │     → persist to tabular_cells
 │         │     → emit SSE cell_update events
 │         │
 │         └── Client fills the grid live as events arrive
 │
 ├─4─► Review & Verify
 │         Click citation badge → TRSidePanel → page N + quote highlighted
 │         Flag colours (green/yellow/red/grey) for at-a-glance risk review
 │
 ├─5─► Chat
 │         POST /tabular-review/:id/chat  (SSE)
 │         LLM uses read_table_cells tool to fetch cells on demand
 │         Response annotated with tabular citations linking back to cells
 │
 └─6─► Export
           exportTabularReviewToExcel()  →  .xlsx download
```
