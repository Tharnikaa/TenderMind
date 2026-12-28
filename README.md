# TenderMind

TenderMind helps a small business discover government tenders, extract eligibility requirements from tender PDFs, match them against a company profile, monitor chosen tenders for changes, and draft grounded bid proposals.

## Setup

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Set environment variables:
   - `GEMINI_API_KEY`
   - `TAVILY_API_KEY`
3. Edit `tendermind/data/company.json` with your company profile.

## Running

Open two terminals in the `tendermind/` directory:

```bash
cd tendermind
python worker.py
```

```bash
cd tendermind
streamlit run app.py
```

## Testing

```bash
pytest
```

## Prototype Scope: What Is Real vs. Simulated

### Real / Implemented
- **Tender Discovery (`discover.py`):** Live web search via the Tavily API restricted to `.gov.in` and `.nic.in` domains, filtering out list/archive pages and deduplicating links in `tendermind/data/seen.json`.
- **PDF Extraction & Clause Verification (`extract.py`):** Extracts selectable text page-by-page using PyMuPDF, extracts structured requirements via Gemini (`gemini-3.5-flash-lite`), normalizes monetary values to integer INR, and verifies each quoted clause against its claimed page.
- **Matching & Eligibility Scoring (`match.py`):** Deterministic comparison for `turnover`, `experience`, and `certificate` (including expiry checks), AI evaluation for `similar_work`, and a strict `>= 85%` + zero failed mandatory items listing rule.
- **Proposal & Checklist Drafting (`draft.py`):** Generates a submission checklist and cover letter grounded strictly in `tendermind/data/company.json`, flagging missing or unverified requirements, and records human approval (`approved_by`, `approved_at`) in `tendermind/data/results.json`.
- **Background Worker & Change Alerts (`worker.py`):** Runs on startup and every 6 hours (`apscheduler<4`) to discover new links and hash visible text of watched URLs (`tendermind/data/watchlist.json`) into `tendermind/data/dates.json`, writing change and load-failure alerts to `tendermind/data/alerts.json`.

### Simulated / Out of Scope for Prototype
- **Sample Company Profile:** Uses a local sample profile (`Sample Tech Pvt Ltd` in `tendermind/data/company.json`) rather than an ERP or multi-user database.
- **Manual PDF Download & Portal Submission:** Automated portal login, CAPTCHA bypassing, and actual bid submission are **not** included. Search returns links only (`"Not yet analysed"` until the user uploads the tender PDF).
- **Selectable-Text PDFs Only:** OCR is not supported; scanned or image-only PDFs are rejected with a clear error message.
- **Public Watchlist Monitoring Only:** `worker.py` checks public HTML pages; pages behind login/CAPTCHA or unreachable URLs trigger a `load_failed` alert for manual review.
- **Local JSON Storage:** All state is stored in local JSON files under `tendermind/data/` using atomic writes (`os.replace`) rather than a remote database.
