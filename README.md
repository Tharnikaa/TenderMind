# TenderMind

> **From Government Tender Discovery to Bid-Ready Intelligence.**

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Frontend-Streamlit-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![Gemini](https://img.shields.io/badge/LLM-Google%20Gemini-4285F4?logo=google&logoColor=white)](https://ai.google.dev/)
[![Tavily](https://img.shields.io/badge/Search-Tavily%20API-0F172A)](https://tavily.com/)
[![PyMuPDF](https://img.shields.io/badge/PDF-PyMuPDF-1E293B)](https://pymupdf.readthedocs.io/)
[![Tests](https://img.shields.io/badge/Tests-Pytest-0A9EDC?logo=pytest&logoColor=white)](https://docs.pytest.org/)

TenderMind is an AI-powered procurement assistant designed to help small and mid-sized businesses discover Indian government tenders, extract and verify eligibility clauses from lengthy tender PDFs, evaluate company qualification, monitor tender updates, and prepare grounded bid documentation with explicit human approval.

[Overview](#overview) · [Key Features](#key-features) · [How It Works](#how-it-works) · [Architecture](#system-architecture) · [Installation](#installation-and-setup) · [Usage](#usage-guide) · [Limitations](#real-implementation-vs-prototype-limitations) · [Roadmap](#roadmap)

---

## Overview

### What TenderMind Does
TenderMind automates the analytical bottleneck between finding a government tender notice and deciding whether—and how—to bid. It combines restricted government web search, page-grounded LLM extraction, deterministic compliance checks, and scheduled change monitoring in a unified Streamlit workspace.

### Problem Statement
Government tender documents are often dozens or hundreds of pages long, dense with legal phrasing, cross-referenced annexures, and strict eligibility thresholds. Small businesses frequently struggle to:
- Discover relevant opportunities across scattered `.gov.in` and `.nic.in` portals.
- Identify every mandatory eligibility condition without missing buried clauses.
- Verify financial, experience, and certification thresholds accurately before investing bid effort.
- Track corrigenda or date changes on shortlisted tenders and assemble grounded bid documentation.

### Proposed Solution
TenderMind breaks the tender lifecycle into verifiable stages:
1. **Discover** official tender links via domain-restricted search.
2. **Extract & Verify** requirements page-by-page, checking every LLM-extracted clause against the actual PDF text.
3. **Deduplicate & Match** consolidated requirements deterministically against the company profile (reserving AI judgment strictly for subjective `similar_work` clauses).
4. **Draft & Approve** grounded checklists, cover letters, and application form entries behind an explicit human sign-off gate.
5. **Monitor** shortlisted tender pages every 6 hours for visible-text changes.

### Target Users
- **Small & Mid-Sized Enterprises (SMEs)** bidding on Indian central and state government tenders.
- **Bid & Proposal Managers** who need fast, auditable eligibility triage before committing engineering or legal review.
- **Procurement & Compliance Teams** tracking active applications and tender portal updates.

---

## Key Features

| Capability | Summary |
| --- | --- |
| **Government Tender Discovery** | Searches `.gov.in` and `.nic.in` domains via the Tavily API, filters out list/archive pages, and deduplicates links in local storage. |
| **Intelligent PDF Extraction** | Extracts selectable text page-by-page using PyMuPDF with section-aware chunking and 1-page boundary overlap via Google Gemini. |
| **Eligibility Requirement Verification** | Validates every extracted candidate against its source page—checking page existence, clause location, monetary values, operators, periods, and mandatory flags. |
| **Three-Stage Requirement Deduplication** | Consolidates duplicate clauses across chunks using exact normalized matching, structured field comparison, and LLM semantic comparison, assigning stable IDs (`REQ-001`, …). |
| **Company Eligibility Matching** | Evaluates `turnover`, `experience`, and `certificate` expiry deterministically against `company.json`, while using Gemini for `similar_work` clauses. |
| **Tender Change Monitoring** | Runs on startup and every 6 hours via APScheduler to discover new links and hash visible HTML text of watched URLs for change or load-failure alerts. |
| **AI-Assisted Bid Proposal Drafting** | Generates a bid cover letter grounded strictly in verified company profile data, flagging missing or unverified items rather than fabricating details. |
| **Submission Checklist Generation** | Produces an actionable submission checklist tied to extracted tender requirements and company compliance records. |
| **Human Approval Workflow** | Requires explicit human review and records `approved_by` and `approved_at` timestamps in `results.json` before a draft is marked approved. |

> **Additional Workspace Capabilities:** The repository also includes a structured **Company Profile & Compliance Vault** (`company_profile.py`), an **AI Form Filling Assistant** (`form_assistant.py`) for AcroForm/non-fillable tender PDFs, and a **`tntenders.gov.in` Public Status Tracker** (`tntenders.py`).

---

## How It Works

TenderMind operates two coordinated workflows: an **interactive bid-preparation pipeline** triggered by the user in Streamlit, and an **autonomous background worker** running on a 6-hour schedule.

```mermaid
flowchart TD
    subgraph Interactive["Interactive Bid Preparation Workflow (Streamlit UI)"]
        A["Government Tender Sources<br/>(.gov.in / .nic.in)"] --> B["Live Tender Discovery<br/>(discover.py)"]
        B --> C["Tender PDF Upload<br/>(app.py)"]
        C --> D["PDF Text Extraction<br/>(PyMuPDF, Page-by-Page)"]
        D --> E["AI Requirement Extraction<br/>(Gemini + Section Chunking)"]
        E --> F["Clause Validation<br/>(validate.py)"]
        F --> G["3-Stage Deduplication<br/>(deduplicate.py -> REQ-001...)"]
        G --> H["Company Profile Matching<br/>(match.py + company.json)"]
        H --> I{"Eligibility Evaluation<br/>(>= 85% & 0 Mandatory Failures)"}
        I -- "Qualifies" --> J["Proposal & Checklist Generation<br/>(draft.py)"]
        I -- "Below Threshold / Failed Mandatory" --> K["Flagged / Excluded from Matches<br/>(pages/matches.py)"]
        J --> L["Human Review & Approval<br/>(approved_by + approved_at)"]
    end

    subgraph Background["Background Worker Workflow (worker.py — Startup + Every 6h)"]
        W1["Scheduled Trigger<br/>(APScheduler)"] --> W2["Run Tender Discovery<br/>(Update seen.json)"]
        W1 --> W3["Fetch Watched URLs<br/>(watchlist.json)"]
        W3 --> W4["Strip HTML & Hash Visible Text<br/>(SHA-256 -> dates.json)"]
        W4 --> W5{"Hash Changed or<br/>Load Failed?"}
        W5 -- "Yes" --> W6["Write Alert<br/>(alerts.json)"]
        W5 -- "No" --> W7["Wait for Next 6h Cycle"]
    end
```

---

## System Architecture

TenderMind uses a modular Python architecture where the Streamlit UI (`app.py`) and background scheduler (`worker.py`) share core domain modules and atomic JSON persistence (`storage.py`).

```mermaid
flowchart LR
    UI["app.py & pages/matches.py<br/>(Streamlit UI + ui.py)"]
    WK["worker.py<br/>(APScheduler 6h Loop)"]

    subgraph Core["Core Intelligence Pipeline"]
        DISC["discover.py<br/>(Tavily .gov.in/.nic.in)"]
        EXT["extract.py<br/>(PyMuPDF + Gemini)"]
        VAL["validate.py<br/>(Clause & Value Checks)"]
        DEDUP["deduplicate.py<br/>(3-Stage Registry)"]
        MATCH["match.py<br/>(Deterministic + AI Match)"]
        DRAFT["draft.py<br/>(Grounded Proposal & Checklist)"]
    end

    subgraph Support["Supporting Modules & Services"]
        LLM["llm.py<br/>(Gemini JSON Client)"]
        STORE["storage.py<br/>(Atomic os.replace JSON)"]
        EXTRAS["company_profile.py / form_assistant.py / tntenders.py"]
    end

    DATA[("tendermind/data/*.json<br/>& uploaded PDFs")]

    UI --> DISC & EXT & MATCH & DRAFT & EXTRAS
    WK --> DISC & EXT & MATCH
    EXT --> VAL --> DEDUP
    EXT & DEDUP & MATCH & DRAFT --> LLM
    DISC & EXT & MATCH & DRAFT & WK & UI & EXTRAS --> STORE
    STORE --> DATA
```

### Core Module Responsibilities

| Module | Responsibility |
| --- | --- |
| `tendermind/app.py` | Main Streamlit application providing Dashboard, Tenders, Eligibility Report, Matches, Proposal & Approval, and Applications views. |
| `tendermind/discover.py` | Queries the Tavily API restricted to `.gov.in` and `.nic.in` domains, filters out directory/archive URLs, and deduplicates links. |
| `tendermind/extract.py` | Extracts selectable PDF text page-by-page with PyMuPDF, performs section-aware chunking with 1-page overlap, and prompts Gemini for structured requirement candidates. |
| `tendermind/validate.py` | Verifies extracted candidates against source pages (page bounds, clause text match, INR/Lakh/Crore normalization, operator, period, and mandatory consistency). |
| `tendermind/deduplicate.py` | Runs 3-stage deduplication (exact normalized, structured comparison, LLM semantic comparison), merges source references, and assigns stable `REQ-001`-style IDs. |
| `tendermind/match.py` | Compares requirements against `company.json` deterministically for `turnover`, `experience`, and `certificate` (including expiry), and uses Gemini for `similar_work`. |
| `tendermind/draft.py` | Generates a submission checklist and cover letter grounded strictly in `company.json` and the matched report. |
| `tendermind/worker.py` | Executes on startup and every 6 hours via `apscheduler` to discover new tenders and hash visible HTML text of watched URLs for change alerts. |

<details>
<summary>Supporting Modules (UI, LLM Wrapper, Storage, Profile, Form Assistant, Portal Tracker)</summary>

- `tendermind/ui.py` — Shared Streamlit CSS theme and HTML card/badge components.
- `tendermind/pages/matches.py` — Standalone Matches page for scoring, filtering qualifying tenders, and managing `watchlist.json`.
- `tendermind/llm.py` — Google Gemini wrapper (`google-genai`) supporting JSON mode and markdown-fence fallback parsing.
- `tendermind/storage.py` — Atomic JSON read/write helpers (`tempfile` + `os.replace`), IST timestamps, and `.env` loading.
- `tendermind/company_profile.py` — Company profile schema normalization, project history, and compliance document vault helpers.
- `tendermind/form_assistant.py` — AcroForm widget detection/population and non-fillable PDF field extraction with CSV/Markdown exports.
- `tendermind/tntenders.py` — Public status checker and application lifecycle tracker for `tntenders.gov.in`.

</details>

---

## Technology Stack

| Category | Technology | Usage in TenderMind |
| --- | --- | --- |
| **Frontend** | `streamlit` | Multi-view web interface (`app.py`, `ui.py`, `pages/matches.py`) |
| **Backend** | Python 3.12 | Core pipeline modules, validation rules, and CLI worker |
| **AI / LLM** | `google-genai` | Gemini-based requirement extraction, semantic deduplication, `similar_work` matching, and proposal/form drafting |
| **Web Search** | `tavily-python` | Domain-restricted tender discovery across `.gov.in` and `.nic.in` |
| **PDF Processing** | `pymupdf` | Page-by-page selectable text extraction and AcroForm widget handling |
| **Scheduling** | `apscheduler<4` | 6-hour background discovery and watchlist monitoring (`BlockingScheduler`) |
| **HTTP Client** | `requests` | Fetching public tender pages for visible-text change hashing and `tntenders.gov.in` status checks |
| **Storage** | Local JSON (`os.replace`) | Atomic file-based persistence under `tendermind/data/` |
| **Testing** | `pytest` | Automated unit and integration test suite under `tests/` |

---

## Detailed Feature Explanation

### 1. Tavily-Based Government Tender Discovery (`discover.py`)
Queries are constructed from the company profile's business category and keywords, then sent to the Tavily Search API with domain restrictions (`gov.in`, `nic.in`). Post-filtering ensures only `.gov.in` and `.nic.in` hostnames are retained and skips generic list/archive pages. Newly discovered URLs are deduplicated against `tendermind/data/seen.json`.

### 2. Page-Aware PDF Chunking & Gemini Extraction (`extract.py`)
PyMuPDF reads selectable text page by page and annotates each page with `[Page N]` markers. If a PDF contains no selectable text, it is rejected rather than silently failing. Pages are grouped into chunks using section-awareness and a **1-page boundary overlap** (`overlap_pages=1`) so requirements spanning page breaks are not lost. Gemini extracts structured candidates containing `category`, `subcategory`, `condition`, `text`, `operator`, `value`, `currency`, `unit`, `period`, `mandatory`, `evidence_required`, and `page`.

### 3. Clause & Numeric Verification (`validate.py`)
Every LLM-extracted candidate undergoes deterministic verification before entering the requirement registry:
- **Page Existence:** Confirms the cited page number is within the PDF's page range.
- **Clause Location:** Searches the cited page (and adjacent pages) using normalized whitespace/punctuation and fuzzy matching to confirm the quoted clause actually appears in the PDF.
- **Monetary & Numeric Support:** Normalizes Indian currency units (`Lakh`, `Crore`, integer INR) and checks that extracted numeric values and operators (`>=`, `<=`, `=`, etc.) are supported by the source text.
- **Period & Mandatory Consistency:** Verifies duration/period claims and mandatory indicators (`must`, `shall`, `mandatory`, etc.).
- **Verification Status:** Assigns `verified`, `needs_review`, or `rejected`—unverified items are never marked as `verified`.

### 4. Three-Stage Deduplication & Stable IDs (`deduplicate.py`)
Because overlapping chunks and multi-section tender documents often repeat eligibility criteria, candidates pass through three consolidation stages:
- **Stage A (Exact Normalized):** Merges candidates with identical normalized text and category.
- **Stage B (Structured Comparison):** Compares structured fields (`category`, `operator`, `value`, `unit`, `period`) while explicitly avoiding merging unrelated criteria that happen to share the same monetary figure; conflicting values are flagged for review.
- **Stage C (Semantic LLM Comparison):** Uses Gemini to classify pairs as `SAME_REQUIREMENT`, `RELATED_BUT_DIFFERENT`, or `UNRELATED`.

Consolidated requirements receive stable sequential IDs (`REQ-001`, `REQ-002`, …), preserve all `source_references` and `pages`, and compute exact pipeline statistics (`raw_candidates`, `validated_candidates`, `duplicates_merged`, `rejected_candidates`, `needs_review`, `total_unique_requirements`).

### 5. Deterministic & AI Eligibility Matching (`match.py`)
Requirements are evaluated against `tendermind/data/company.json`:
- **Deterministic Checks:** `turnover` and `experience` are compared numerically (missing or unparseable values resolve to `Needs verification`). `certificate` requirements check presence and verify `expires >= today` (expired certificates are marked `Not satisfied`).
- **AI Evaluation:** `similar_work` clauses are evaluated by Gemini against the company's past projects and capabilities; uncertain cases default to `Needs verification`.
- **Listing Threshold:** A tender qualifies for the **Matches** view only when its match score is **≥ 85%** **and** **zero mandatory requirements** are marked `Not satisfied`. Warnings are displayed when mandatory items are `Missing` or `Needs verification`.

### 6. Grounded Proposal Generation & Human Approval (`draft.py`)
`draft.py` generates a submission checklist and cover letter using only facts present in `company.json` and the evaluated requirement report. Missing or unverified items are explicitly flagged instead of being invented. Before any proposal is finalized, a user must review and record approval (`approved_by` and `approved_at`) in `tendermind/data/results.json`.

### 7. Six-Hour Background Monitoring & Change Detection (`worker.py`)
`worker.py` runs immediately on startup and repeats every **6 hours** (`apscheduler`). In each cycle, it runs tender discovery and checks every URL in `tendermind/data/watchlist.json`:
- Strips `<script>`, `<style>`, HTML tags, and volatile counters/session tokens.
- Computes a **SHA-256 hash** of the normalized visible text and stores it in `tendermind/data/dates.json`.
- Raises a change alert in `tendermind/data/alerts.json` if the hash differs from the previous check, or a `load_failed` alert if the page cannot be fetched (e.g., network error, timeout, or login wall).

---

## Real Implementation vs Prototype Limitations

| Area | Implemented Functionality | Simulated / Manually Handled | Future Possibilities |
| --- | --- | --- | --- |
| **Tender Discovery** | Live Tavily search restricted to `.gov.in` & `.nic.in`, list-page filtering, deduplication in `seen.json`. | Search returns links only (`"Not yet analysed"` until a PDF is uploaded or fetched). | Direct API/RSS integrations with CPPP, GeM, and state e-procurement portals. |
| **PDF Ingestion** | Page-by-page selectable text extraction with PyMuPDF (`[Page N]`), section-aware chunking. | User manually downloads tender PDFs from portals and uploads them; scanned/image-only PDFs are rejected. | Built-in OCR pipeline for scanned/image-based tender PDFs and automated PDF retrieval. |
| **Requirement Analysis** | Structured Gemini extraction, deterministic clause/value validation, 3-stage deduplication (`REQ-001`…). | Complex tables or scanned annexures may require manual review (`needs_review`). | Specialized table/BOQ parsers and cross-document addendum diffing. |
| **Eligibility & Profile** | Deterministic checks (`turnover`, `experience`, `certificate` expiry), AI `similar_work`, 85% + 0 mandatory failure rule. | Uses a single local company profile (`company.json`) with sample starter data. | Multi-company / multi-tenant profiles with role-based access control. |
| **Bid Drafting & Forms** | Grounded checklist & cover letter (`draft.py`), AcroForm & non-fillable form assistant (`form_assistant.py`), `approved_by`/`approved_at` gate. | Actual portal login, DSC signing, CAPTCHA handling, and final bid submission are manual. | Assisted pre-submission validation packages and ERP/CRM document sync. |
| **Monitoring & Storage** | 6-hour APScheduler worker, SHA-256 visible-text hashing, `tntenders.gov.in` public status checks, atomic local JSON storage. | Pages behind login or CAPTCHA trigger `load_failed` / `Check Manually` alerts; all state is stored in local JSON files. | PostgreSQL/SQLite backend, webhook/email notifications, and corrigendum PDF diffing. |

---

## Project Structure

```text
Tender AI Agent/
├── .env.example                     # Template for GEMINI_API_KEY and TAVILY_API_KEY
├── .gitignore
├── README.md
├── render.yaml                      # Render deployment configuration (1 GB persistent disk)
├── requirements.txt                 # Python dependencies
├── start.sh                         # Combined startup script for worker.py + Streamlit
├── tendermind/
│   ├── app.py                       # Main Streamlit application
│   ├── ui.py                        # Shared Stitch-inspired theme and HTML components
│   ├── company_profile.py           # Company profile schema, normalization & compliance vault
│   ├── discover.py                  # Tavily .gov.in / .nic.in tender discovery
│   ├── extract.py                   # PyMuPDF text extraction & Gemini candidate extraction
│   ├── validate.py                  # Clause, page, monetary & operator verification
│   ├── deduplicate.py               # 3-stage deduplication & stable REQ-NNN IDs
│   ├── match.py                     # Deterministic + AI eligibility matching
│   ├── draft.py                     # Grounded proposal & checklist drafting
│   ├── form_assistant.py            # AcroForm & non-fillable PDF form filling assistant
│   ├── tntenders.py                 # tntenders.gov.in public status checker & tracker
│   ├── worker.py                    # 6-hour APScheduler discovery & change-detection worker
│   ├── llm.py                       # Google Gemini client wrapper
│   ├── storage.py                   # Atomic JSON persistence (os.replace)
│   ├── pages/
│   │   └── matches.py               # Qualifying tenders & watchlist selection page
│   ├── .streamlit/
│   │   └── config.toml
│   └── data/                        # Local JSON state, sample tender PDFs & documents/
└── tests/
    ├── test_company_profile.py
    ├── test_extraction_pipeline.py
    ├── test_form_assistant.py
    ├── test_tendermind.py
    └── test_tntenders.py
```

---

## Installation and Setup

### Prerequisites
- Python **3.10+** (developed and tested on Python **3.12**)
- A **Google Gemini API key** (`GEMINI_API_KEY`)
- A **Tavily API key** (`TAVILY_API_KEY`)

### 1. Clone and Install Dependencies

```bash
git clone https://github.com/Tharnikaa/TenderMind.git
cd TenderMind
pip install -r requirements.txt
```

### 2. Configure API Keys

Copy `.env.example` to `.env` (loaded automatically by `tendermind/storage.py`) or export the variables in your shell:

```bash
cp .env.example .env
```

```env
GEMINI_API_KEY=your_gemini_api_key_here
TAVILY_API_KEY=your_tavily_api_key_here
```

### 3. Configure Company Profile

Edit `tendermind/data/company.json` with your business details (turnover, experience years, certificates with expiry dates, and past projects), or update them interactively from the **Dashboard** in the Streamlit UI.

### 4. Run the Application

Open two terminals inside the `tendermind/` directory:

**Terminal 1 — Start the Background Worker**
```bash
cd tendermind
python worker.py
```

**Terminal 2 — Start the Streamlit Web Application**
```bash
cd tendermind
streamlit run app.py
```

> **Cloud Deployment (Render):** The repository includes [`render.yaml`](render.yaml) and [`start.sh`](start.sh), which launch both `worker.py` and `streamlit run app.py` together and mount a 1 GB persistent disk at `/opt/render/project/src/tendermind/data`.

---

## Usage Guide

1. **Set Up Company Profile:** Open the **Dashboard** view to review or update company financials, certifications (with expiry dates), past projects, and compliance documents.
2. **Discover or Upload Tenders:**
   - Use **Tenders** (or let `worker.py` run) to discover `.gov.in` / `.nic.in` tender links.
   - Download the tender PDF from the official portal and upload it in the **Tenders** view along with its source URL.
3. **Review Eligibility Report:** Inspect the **Eligibility Report** view to see extracted requirements (`REQ-001`, …), verification statuses (`verified` / `needs_review` / `rejected`), page citations, and per-item match outcomes.
4. **Shortlist Qualifying Matches:** Open the **Matches** view (`>= 85%` score and zero failed mandatory items) and add target tenders to your watchlist so `worker.py` monitors them for updates.
5. **Draft, Fill Forms & Approve:** In **Proposal & Approval**, generate the grounded submission checklist and cover letter, optionally use the Form Filling Assistant to map/export application fields, and record human approval (`approved_by`, `approved_at`).
6. **Track Applications & Alerts:** Monitor application stages and `tntenders.gov.in` public statuses in **Applications**, and check **Dashboard** alerts for any webpage changes detected by `worker.py`.

### UI Preview

> *Screenshots are not currently committed to the repository. Add screenshots to `docs/images/` and link them below:*
> - `[Placeholder: Dashboard & Company Profile View]`
> - `[Placeholder: Eligibility Report & Verified Clauses View]`
> - `[Placeholder: Matches & Proposal Approval View]`

---

## Testing

Run the test suite from the repository root using `pytest`:

```bash
pytest
```

The test files in `tests/` are designed to validate:
- `tests/test_extraction_pipeline.py` — Page-aware chunking, clause verification, numeric/currency normalization, and 3-stage deduplication.
- `tests/test_tendermind.py` — Matching rules (85% threshold, mandatory failure exclusion, certificate expiry), grounded drafting, atomic storage, discovery domain filtering, and worker visible-text hashing.
- `tests/test_company_profile.py` — Company profile schema normalization, project management, and compliance document tracking.
- `tests/test_form_assistant.py` — Form field extraction, company mapping, validation, and PDF/CSV/Markdown exports.
- `tests/test_tntenders.py` — `tntenders.gov.in` public status parsing, manual-auth detection, and application lifecycle transitions.

---

## Data Storage and Security Considerations

- **Local JSON Storage:** All application state (`company.json`, `seen.json`, `results.json`, `watchlist.json`, `dates.json`, `alerts.json`, `applications.json`, `form_sessions.json`, `documents.json`) is stored locally under `tendermind/data/`.
- **Atomic Writes:** `storage.py` writes data to a temporary file in the target directory and swaps it via `os.replace` to prevent partial or corrupted JSON writes.
- **API Key Handling:** `GEMINI_API_KEY` and `TAVILY_API_KEY` are read from environment variables or a local `.env` file (excluded from git via `.gitignore`). Never commit API keys to the repository.
- **Human-in-the-Loop Gate:** AI-generated proposals, checklists, and form drafts are explicitly labeled as drafts and require recorded human approval (`approved_by`, `approved_at`) before bid submission.

---

## Roadmap

The following items represent **planned or potential future improvements** beyond the current prototype:

- [ ] **OCR Support:** Add OCR preprocessing (e.g., Tesseract or vision-based extraction) for scanned or image-only tender PDFs.
- [ ] **Automated Tender Document Retrieval:** Automate PDF fetching where portals expose direct public document links without CAPTCHAs.
- [ ] **Multi-Company Profiles:** Support multiple business entities and team workspaces instead of a single `company.json`.
- [ ] **Database Integration:** Migrate from local JSON files to SQLite or PostgreSQL for concurrent access, indexing, and audit history.
- [ ] **Advanced Tender Monitoring:** Diff newly published corrigendum PDFs against baseline tender requirements and send email/webhook notifications.
- [ ] **Improved Eligibility Intelligence:** Add structured BOQ/line-item parsing and joint-venture/consortium eligibility calculations.
- [ ] **Additional Government Portal Integrations:** Extend public status tracking beyond `tntenders.gov.in` to CPPP, GeM, and other state e-procurement portals.

---

## Contributing

Contributions, bug reports, and documentation improvements are welcome:

1. Fork the repository and create a feature branch (`git checkout -b feature/your-feature`).
2. Install dependencies (`pip install -r requirements.txt`) and ensure all tests pass (`pytest`).
3. Keep changes modular and avoid committing `.env` files, API keys, or local runtime data.
4. Open a Pull Request describing what changed and how it was tested.

---

## Disclaimer and License

**Disclaimer:** TenderMind is an AI-assisted prototype for tender analysis and bid preparation. Extracted requirements, eligibility scores, and drafted proposals must always be independently verified by qualified personnel against the official tender documents before submitting a bid.

**License:** No `LICENSE` file is currently included in this repository. A license (such as MIT or Apache-2.0) should be added before public redistribution or commercial use.
