# TenderMind

**AI-Powered Government Tender Discovery, Eligibility Verification & Bid Preparation Desk**

TenderMind helps small and mid-sized businesses discover Indian government tenders (`.gov.in` / `.nic.in`), extract and verify eligibility clauses from tender PDFs, evaluate eligibility against a structured company profile, fill application forms, draft grounded proposals, and monitor watched tenders for updates.

---

## Key Features

- **Government Tender Discovery (`discover.py`)** — Searches `.gov.in` and `.nic.in` portals via the Tavily API, filters out list/archive pages, and deduplicates discovered URLs in `tendermind/data/seen.json`.
- **Verified PDF Clause Extraction (`extract.py`, `validate.py`, `deduplicate.py`)**
  - Extracts selectable text page-by-page with PyMuPDF and section-aware chunking (`overlap_pages=1`).
  - Validates extracted clauses against source pages (exact/fuzzy clause matching, Lakh/Crore INR normalization, operator, period, and mandatory flag checks), assigning `verified`, `needs_review`, or `rejected`.
  - Runs 3-stage deduplication (exact normalized match, structured field match, and LLM semantic comparison) to produce stable requirement IDs (`REQ-001`, …).
- **Deterministic + AI Eligibility Matching (`match.py`, `company_profile.py`)**
  - Evaluates `turnover`, `experience`, and `certificate` (including expiry dates) deterministically against `tendermind/data/company.json`.
  - Uses Gemini to assess `similar_work` clauses.
  - Surfaces qualifying tenders on the **Matches** view only when the score is **≥ 85%** with **zero failed mandatory requirements**.
- **AI Form Filling Assistant & Proposal Drafting (`form_assistant.py`, `draft.py`)**
  - Extracts structured facts from uploaded compliance/company documents (marked unverified until human review).
  - Detects fillable AcroForm widgets or extracts fields from non-fillable PDFs, maps values from `company.json`, and flags missing data.
  - Populates fillable PDF copies (preserving originals) and exports copy-ready CSV / Markdown entry sheets.
  - Generates a grounded submission checklist and cover letter with a mandatory human approval gate (`approved_by`, `approved_at`).
- **Application & Public Portal Tracking (`tntenders.py`)** — Tracks bid lifecycle stages (`Draft Approved` → `Awarded`) and checks public tender status on `tntenders.gov.in` with rate-limiting and manual-auth/CAPTCHA detection.
- **Background Monitoring & Alerts (`worker.py`)** — Runs on startup and every 6 hours via `apscheduler` to discover new tenders, analyze links, and hash visible HTML text of watched URLs to raise change or load-failure alerts.

---

## Application Views

The Streamlit UI (`tendermind/app.py`, styled in `tendermind/ui.py`) provides six core views:

| View | Purpose |
| --- | --- |
| **Dashboard** | High-level metrics, change alerts, and structured company profile & compliance vault management |
| **Tenders** | Upload tender PDFs, run live discovery, and browse discovered tender links |
| **Eligibility Report** | Clause-by-clause extraction results, verification status, and requirement scoring |
| **Matches** | Qualifying tenders (≥ 85%, zero mandatory failures) and watchlist selection |
| **Proposal & Approval** | Submission checklist, AI-drafted cover letter, AI Form Assistant, and human sign-off |
| **Applications** | Application status tracking and `tntenders.gov.in` public status checks |

---

## Project Structure

```text
Tender AI Agent/
├── .env.example                 # Environment variable template
├── render.yaml                  # Render deployment blueprint (with persistent disk)
├── requirements.txt             # Python dependencies
├── start.sh                     # Production startup script (worker + Streamlit)
├── tendermind/
│   ├── app.py                   # Main Streamlit application
│   ├── ui.py                    # Shared theme and HTML UI components
│   ├── pages/matches.py         # Standalone Matches view
│   ├── company_profile.py       # Company profile schema, normalization & compliance vault
│   ├── discover.py              # Tavily web search for .gov.in / .nic.in tenders
│   ├── extract.py               # PyMuPDF text extraction & Gemini candidate extraction
│   ├── validate.py              # Clause verification & normalization checks
│   ├── deduplicate.py           # 3-stage requirement deduplication
│   ├── match.py                 # Eligibility scoring & matching rules
│   ├── draft.py                 # Grounded checklist & cover letter generation
│   ├── form_assistant.py        # AcroForm & non-fillable PDF form filling assistant
│   ├── tntenders.py             # tntenders.gov.in public status checker & tracker
│   ├── worker.py                # 6-hour scheduled discovery & change-detection worker
│   ├── llm.py                   # Gemini client wrapper with JSON mode & retries
│   ├── storage.py               # Atomic JSON persistence (os.replace)
│   └── data/                    # Local JSON state, sample tender PDFs & documents/
└── tests/                       # Pytest test suite (54 tests)
    ├── test_company_profile.py
    ├── test_extraction_pipeline.py
    ├── test_form_assistant.py
    ├── test_tendermind.py
    └── test_tntenders.py
```

---

## Quickstart

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Copy `.env.example` or export the required API keys in your environment:

```bash
GEMINI_API_KEY=your_gemini_api_key
TAVILY_API_KEY=your_tavily_api_key
```

### 3. Configure Company Profile

Edit `tendermind/data/company.json` directly or update it through the **Dashboard** in the web UI.

### 4. Run Locally

Open two terminals inside the `tendermind/` directory:

**Terminal 1 — Background Worker**
```bash
cd tendermind
python worker.py
```

**Terminal 2 — Streamlit Web App**
```bash
cd tendermind
streamlit run app.py
```

---

## Deployment (Render)

The repository includes [`render.yaml`](render.yaml) and [`start.sh`](start.sh) for single-service deployment on Render:

- Runs both `worker.py` and `streamlit run app.py` with clean signal handling.
- Mounts a 1 GB persistent disk at `/opt/render/project/src/tendermind/data` for local JSON state and uploaded documents.
- Requires `GEMINI_API_KEY` and `TAVILY_API_KEY` to be configured in Render environment variables.

---

## Testing

Run the full test suite from the repository root:

```bash
pytest
```

All 54 unit and integration tests cover company profile normalization, extraction/validation/deduplication, matching rules, form assistant workflows, `tntenders.gov.in` status parsing, and worker/storage behavior.

---

## Prototype Scope & Limitations

- **Selectable-Text PDFs Only:** Scanned or image-only PDFs are rejected with an error message (OCR is not included).
- **No Automated Portal Login or Submission:** Automated authentication, CAPTCHA solving/bypassing, and final portal submission are intentionally out of scope. Pages behind login or CAPTCHA trigger a `Check Manually` / `load_failed` alert.
- **Local JSON Storage:** State is persisted atomically (`os.replace`) in local JSON files under `tendermind/data/` rather than a remote database.
- **Human-in-the-Loop:** AI-extracted document facts, form field drafts, checklists, and proposals require explicit human review and approval before submission.
