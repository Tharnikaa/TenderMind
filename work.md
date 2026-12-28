# TenderMind — Workload Split (`work.md`)

**Deadline:** Tuesday 29 December 2026, submit by 9:00 PM (Feature freeze: Tue 2:00 PM).
**Note:** Core engineering modules (`llm.py`, `extract.py`, `discover.py`, `storage.py`, `match.py`, `draft.py`, `app.py`, `ui.py`, `pages/matches.py`, `worker.py`) and 17 unit tests (`tests/test_tendermind.py`) are implemented. Remaining work below is split between **2 people**.

---

## Shared Setup & Ground Rules (Everyone — Sun Night)

Before splitting off, all 3 members must agree on and complete:
- [x] Sync on the GitHub repo and `tendermind/` folder structure.
- [x] Install dependencies:
  ```bash
  pip install -r requirements.txt
  # or: pip install pymupdf streamlit tavily-python "apscheduler<4" requests google-genai
  ```
- [x] Set `GEMINI_API_KEY` and `TAVILY_API_KEY` as environment variables (never commit keys to the repo).
- [x] Lock in the JSON schemas in `data/` (`company.json`, `seen.json`, `results.json`, `watchlist.json`, `dates.json`, `alerts.json`) as defined in `plan (3).md`.
- [x] Run both `streamlit run app.py` and `python worker.py` from inside the `tendermind/` directory.

---

## Person 1: AI, PDF Extraction & Tender Discovery

**Owned files:** `tendermind/llm.py`, `tendermind/extract.py`, `tendermind/discover.py`, sample tender PDFs, `README.md` (setup & simulated scope).

### Engineering Tasks
- [x] **`llm.py`:** Implement `ask_llm(prompt)` using `gemini-3.5-flash-lite` with JSON mode (`response_mime_type='application/json'`) plus retry/fallback parsing.
- [x] **`extract.py`:**
  - Read tender PDFs via PyMuPDF (`fitz`) with `[Page N]` markers and chunked pages.
  - Extract requirements as JSON with fixed `type` values: `turnover`, `experience`, `certificate`, `similar_work`, `other`.
  - Normalize monetary values to integer INR.
  - Verify each quoted clause exists on its claimed page after normalizing whitespace, case, and hyphens.
- [x] **`discover.py`:**
  - Build search queries from `data/company.json`.
  - Query Tavily with `include_domains=['gov.in', 'nic.in']` and post-filter `.gov.in` / `.nic.in` hostnames.
  - Wrap search calls in `try`/`except` so offline runs fail gracefully.
- [ ] **Sample Data:** Download 3 real tender PDFs with selectable text and verify `extract.py` output on all 3 by hand.

### Testing & Presentation Share
- [ ] Verify no duplicate links are added when the same search runs twice.
- [ ] Write the **Architecture & AI Extraction** slides + clearly document what is simulated in `README.md`.
- [ ] Record/present the **Search & PDF Extraction** segment of the demo.

**Done when:** All 3 sample PDFs extract accurate requirements with verified page clauses, and `discover.py` returns clean `.gov.in`/`.nic.in` links without crashing offline.

---

## Person 2 (Tharnikaa): Storage, Matching Engine, Proposal Drafting & Unit Tests

**Owned files:** `tendermind/storage.py`, `tendermind/data/company.json`, `tendermind/match.py`, `tendermind/draft.py`, `tests/test_tendermind.py`.

### Engineering Tasks
- [x] **`data/company.json` & `storage.py`:**
  - Create sample `company.json`.
  - Implement atomic JSON reads/writes (write to temp file + `os.replace`) and auto-initialize missing `data/*.json` files with empty defaults.
- [x] **`match.py`:**
  - Deterministic numeric comparison for `turnover` and `experience` (unparseable/null → `Needs verification`).
  - Deterministic check for `certificate` presence and expiry (`expires >= today`; expired → `Not satisfied`).
  - Use `ask_llm` only for `similar_work` (if unsure → `Needs verification`); mark `other` as `Needs verification`.
  - Calculate `Match % = satisfied ÷ total × 100`.
  - Enforce listing rule: ≥ 85% **and** zero mandatory items marked `Not satisfied`. Surface warnings when mandatory items are `Missing` or `Needs verification`.
- [x] **`draft.py`:**
  - Generate submission checklist and proposal draft using **only** `company.json` data (no hallucinated credentials).
  - Save reports, checklists, drafts, and human approval fields (`approved_by`, `approved_at`) to `results.json`.

### Testing & Presentation Share
- [x] Implement/run automated tests in `tests/test_tendermind.py` for:
  - 6 of 6 satisfied → listed at 100%
  - 5 of 6 satisfied (83%) → not listed
  - 9 of 10 satisfied with 1 failed mandatory item → not listed
  - No API keys committed in the repo
- [x] Write the **Problem, Solution & Matching Logic** slides (see `slides_tharnikaa.md`).
- [ ] Record/present the **Matching & Proposal Drafting** segment of the demo.

**Done when:** A tender with a failed mandatory requirement never appears on the matching page, and all scoring/drafting tests pass.

---

## Person 3: Streamlit UI, Background Worker & Demo Packaging

**Owned files:** `tendermind/app.py`, `tendermind/ui.py`, `tendermind/pages/matches.py`, `tendermind/worker.py`, final slide deck & demo video.

### Engineering Tasks
- [x] **`app.py` (and `ui.py`):**
  - Upload tender PDF + enter tender URL.
  - Display extracted requirements, match report, mandatory warnings, and worker alerts (`alerts.json`).
  - Display generated checklist & proposal draft, and record human approval (`approved_by`, `approved_at`) into `results.json`.
- [x] **`pages/matches.py`:**
  - Display qualifying tenders (≥ 85% and no failed mandatory items).
  - Let the user tick "I want to apply" and persist selections to `watchlist.json` (must stay ticked after page reload).
  - Show unanalysed links from `seen.json` as `"Not yet analysed"`.
- [x] **`worker.py`:**
  - Run immediately at startup, then every 6 hours (`apscheduler<4`).
  - Run `discover.py` and save new links to `seen.json`.
  - Check `watchlist.json` URLs by stripping HTML tags, hashing visible text into `dates.json`, and writing change or load-failure alerts to `alerts.json`.

### Testing & Presentation Share
- [ ] Run end-to-end UI & worker tests:
  - Ticked tender stays ticked after browser reload.
  - Local `python -m http.server` page-change test triggers an alert in `alerts.json`.
  - No-internet test: worker records failure alert and keeps running.
- [ ] Assemble the final **Slide Deck** (combining everyone's slides + Flow & Future Work) and stitch/record the **Demo Video & Script**.

**Done when:** End-to-end flow works from upload → match → watchlist → proposal approval, and changing a date on a local test page creates an alert in the UI.

---

## Sync Checkpoints & Schedule

| When | Milestone | Who Syncs |
| --- | --- | --- |
| **Sun Night** | Repo setup, dependencies, `company.json` & JSON contracts locked, first Gemini call works | All 3 |
| **Mon Morning** | `extract.py` works on 1 PDF; `storage.py` & `match.py` on sample data; `app.py` skeleton up | Parallel |
| **Mon Afternoon** | All 3 PDFs verified; `pages/matches.py` & `draft.py` wired up | Parallel |
| **Mon Night** | **First full run:** PDF upload → extract → match → watchlist → proposal draft | All 3 |
| **Tue Morning** | `discover.py`, `worker.py`, `alerts.json`, and human approval integrated | All 3 |
| **Tue 2:00 PM** | **Feature Freeze** — no new features; bug fixes & tests only | All 3 |
| **Tue Evening** | Run full 7-item test checklist, finalize `README.md`, slides, and demo video | All 3 |
| **Tue 9:00 PM** | **Submit** | All |

---

## Remaining Work — 2-Person Split

### Member 1 (Tharnikaa): Sample PDFs, Live Extraction/Matching Verification & Proposal Demo
- [x] Download **3 real tender PDFs** with selectable text into `tendermind/data/` and verify `extract.py` + `match.py` output on all 3 by hand.
- [x] Run the full live UI flow: upload PDF → extract → match → generate grounded checklist & proposal draft → record human approval (`approved_by`, `approved_at`).
- [x] Update `README.md` to clearly document what is simulated vs real (per `plan (3).md`).
- [x] Write the **Problem, Solution & Matching Logic** slides (see `slides_tharnikaa.md`).
- [ ] Record/present the **PDF Extraction, Matching & Proposal Drafting** segment of the demo.

### Member 2 (Teammate): End-to-End Worker/UI Tests, Final Slide Deck & Demo Packaging
- [ ] Verify `discover.py` returns clean `.gov.in`/`.nic.in` links and adds no duplicate links when run twice.
- [ ] Run end-to-end live UI & worker tests:
  - Ticked tender in `Matches` stays ticked after browser reload.
  - Local `python -m http.server` page-change test triggers an alert in `alerts.json` and displays in the UI.
  - No-internet test: worker records failure alert and keeps running.
- [ ] Write the **Architecture, Flow & Future Work** slides and assemble the final slide deck.
- [ ] Record/present the **Search, Watchlist & Alerts** demo segment and stitch the final **Demo Video & Script**.
