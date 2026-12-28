# TenderMind prototype: detailed design

27 Dec 2026 · @Thar

## Overview

TenderMind helps a small business find tenders, check whether it qualifies and prepare a draft bid. This document describes the planned prototype, built by team Dynamites for OpenVerse ’26.

Tenders are spread across many portals, their documents are long, and one missed condition can disqualify a bid. The prototype addresses this with one flow: search, extract requirements, match, choose, watch for changes and draft.

| Area | In the prototype | Full product |
| --- | --- | --- |
| Discovery | Web search through a search API | Many supported portals |
| Documents | Uploaded PDFs with selectable text | Automatic download and OCR |
| Matching | One sample company | Many companies with separate workspaces |
| Monitoring | Checks chosen tender pages every 6 hours | Full corrigendum tracking |
| Submission | Human approval of the draft only | Assisted portal submission |

## System architecture

The background worker finds and watches tenders, while the app analyses uploaded PDFs and records the user’s choices.

## How each agent works

Each agent is a Python module with one job. A search returns links only, so a tender is scored after its PDF is uploaded.

### Discovery (`discover.py`)

1. Builds a search query from the company’s `business` and `state` in `data/company.json`.
2. Sends it to Tavily with `include_domains=["gov.in", "nic.in"]`.
3. Post-filters hostnames to `.gov.in` and `.nic.in` links and adds new ones to `seen.json` (`{url: title}`).

### Monitoring (`worker.py`)

1. Runs at start, then every 6 hours (`apscheduler<4`), while the computer is on.
2. Calls discovery and raises an alert in `alerts.json` for each new link.
3. Opens each chosen tender page in `watchlist.json`, strips HTML tags, and hashes the visible text.
4. Compares the hash against `dates.json` and raises an alert if the content changed or the page could not be loaded (network errors are caught with `try`/`except` so the worker keeps running).

### Extraction (`extract.py`)

1. Reads the PDF with PyMuPDF and chunks pages with `[Page N]` markers.
2. Calls `llm.py` (`gemini-2.5-flash` in JSON mode with retry/fallback parsing) to extract each requirement as JSON with `page`, `clause`, and fixed `type` (`turnover`, `experience`, `certificate`, `similar_work`, `other`), normalizing monetary values to integer INR.
3. Checks in code that the quoted clause appears on that page after normalizing whitespace, case, and hyphens.

### Matching (`match.py`)

1. Compares `turnover` and `experience` numerically in code (unparseable or `null` values become `Needs verification`).
2. Checks `certificate` presence and expiry (`expires >= today`; expired certificates are marked `Not satisfied`).
3. Asks Gemini only about `similar_work` (`Needs verification` if unsure); marks `other` as `Needs verification`.
4. Marks each requirement and saves the report to `results.json`.

### Drafting and approval (`draft.py`, `app.py`)

The AI writes a checklist and proposal using company records only. It flags missing information instead of inventing it. A person approves the draft, and `app.py` stores `draft`, `checklist`, `approved_by`, and `approved_at` inside that tender’s entry in `results.json`.

## Data files and matching rules

The programs share information through JSON files in the `data` folder, managed by `storage.py` using atomic writes (temp file + `os.replace`) and automatic initialization of missing files with empty defaults.

| File | Holds | Written by |
| --- | --- | --- |
| `company.json` | Company profile | Team, by hand |
| `seen.json` | Tender links already found (`{url: title}`) | Worker |
| `results.json` | Tenders, requirement reports, drafts, checklists, and approvals | App |
| `watchlist.json` | Tenders the user chose (`[{"url", "title"}]`) | Matching page |
| `dates.json` | Visible-text hashes and `last_checked` timestamps per chosen page | Worker |
| `alerts.json` | New tenders and page-change / load-failure alerts | Worker |

A requirement in a report looks like this (fixed `type` values: `turnover`, `experience`, `certificate`, `similar_work`, `other`):

```json
{
  "type": "turnover",
  "text": "exact clause from the tender",
  "page": 4,
  "mandatory": true,
  "value": 5000000,
  "status": "Satisfied"
}
```

Each entry in `results.json` stores the tender report alongside its draft and approval state:

```json
{
  "url": "https://example.gov.in/tender/123",
  "title": "Sample Tender",
  "report": [],
  "checklist": [],
  "draft": "",
  "approved_by": null,
  "approved_at": null
}
```

### Matching rules

- **Status:** `Satisfied`, `Not satisfied`, `Missing` or `Needs verification`.
- **Score:** satisfied requirements ÷ all requirements × 100.
- **Listed:** 85% or more, with no mandatory item `Not satisfied`.
- **Warning:** a mandatory item is `Missing` or `Needs verification`.

With 6 requirements, 5 satisfied gives 83%, so that tender is not listed.

## Screens, setup and running

The app is built as a multipage Streamlit app (`app.py` and `pages/matches.py`), so all screens are written in Python.

| Screen | File | What the user does |
| --- | --- | --- |
| Upload | `app.py` | Adds a tender PDF and its link |
| Report | `app.py` | Reads each requirement, its status and clause |
| Matching tenders | `pages/matches.py` | Ticks the tenders to apply for |
| Alerts | `app.py` | Sees new tenders and changes |
| Proposal | `app.py` | Reads the draft and approves it |

### Setup

1. Install the libraries:
   ```bash
   pip install pymupdf streamlit tavily-python "apscheduler<4" requests google-genai
   ```
2. Set `GEMINI_API_KEY` and `TAVILY_API_KEY` as environment variables.
3. Fill in `data/company.json`.

### Running

Open two terminals in the project folder. Run `python worker.py` in one and `streamlit run app.py` in the other.

## Testing, limits and future work

| Test | Expected result |
| --- | --- |
| All 6 requirements satisfied | Listed at 100% |
| 5 of 6 satisfied | Not listed |
| 9 of 10, failed item mandatory | Not listed |
| Same search run twice | No duplicate links |
| Date changed on our own test page | Alert raised |
| No internet | Failure recorded, worker keeps running |

### Limits

- Search results can be old, incomplete or already closed.
- Pages behind a CAPTCHA or login are not read.
- Visible-text hashing can trigger false alerts on pages with dynamic content (such as timestamps or visitor counters).
- AI extraction can be wrong, so a person checks each clause.
- Nothing is submitted to any portal.

### Future work

- More portals through permitted access or official APIs
- OCR for scanned tenders
- A database and separate company workspaces
- Full corrigendum comparison and assisted submission
