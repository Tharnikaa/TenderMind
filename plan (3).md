# TenderMind Prototype: Implementation Plan

**Deadline:** Tuesday 29 December 2026, submit by 9 PM (assumes "29th midnight" means the end of the 29th).

## 1. Scope

1. Build a sample company profile.
2. Search the web for new tenders with a search API.
3. Read a tender PDF and extract its requirements.
4. Match requirements against the company and calculate a match percentage.
5. List tenders at 85% or more on a matching page. The user chooses which to apply for.
6. Run a background worker that finds new tenders and checks the chosen ones for changes.
7. Draft a checklist and proposal, then record human approval.

**Not included:** real portal submission, login, OCR, database, bypassing CAPTCHAs.

**Limit:** a web search returns links only. A tender gets a score after its PDF is uploaded. Until then it shows as "Not yet analysed".

## 2. Flow

1. `worker.py` searches and saves new links.
2. The user downloads a tender PDF, uploads it and enters its link.
3. `extract.py` lists the requirements.
4. `match.py` marks each one and saves the report.
5. The matching page lists tenders that qualify.
6. The user ticks "I want to apply".
7. The worker checks those tenders for visible-text changes and raises alerts.
8. `draft.py` writes the proposal, and the user approves it.

## 3. Folder structure

```
tendermind/
  app.py              upload, report, alerts, proposal, approval
  pages/matches.py    matching tenders and watchlist selection
  discover.py         web search
  extract.py          PDF to requirements
  match.py            requirements to report
  draft.py            checklist and proposal
  worker.py           scheduled checks
  llm.py              ask_llm(prompt)
  storage.py          load and save JSON
  data/               JSON files and tender PDFs
```

All JSON files live in `data/` and are read/written via `storage.py` using atomic writes (temp file + `os.replace`) and auto-initialization of missing files with empty defaults. Start both programs from the `tendermind` folder.

## 4. Data formats (agree on these first)

**data/company.json** (sample values)

```json
{"name": "Sample Tech Pvt Ltd", "business": "software development",
 "state": "Tamil Nadu", "turnover": 8000000, "experience_years": 4,
 "certificates": [{"name": "ISO 9001", "expires": "2027-06-30"}]}
```

**Requirement** (output of `extract.py`; `type` is one of `turnover`, `experience`, `certificate`, `similar_work`, `other`; monetary values normalized to integer INR)

```json
{"type": "turnover", "text": "exact clause", "page": 4,
 "mandatory": true, "value": 5000000}
```

**data/results.json** (output of `match.py` and `draft.py`)

```json
[{"url": "tender link", "title": "tender title",
  "report": [{"type": "turnover", "text": "exact clause", "page": 4,
              "mandatory": true, "value": 5000000, "status": "Satisfied"}],
  "checklist": [], "draft": "", "approved_by": null, "approved_at": null}]
```

`status` is one of: `Satisfied`, `Not satisfied`, `Missing`, `Needs verification`.

| File | Format / Holds | Written by | Read by |
| --- | --- | --- | --- |
| `seen.json` | `{url: title}` | worker | app |
| `results.json` | List of tender reports, drafts, and approvals | app (`match.py`, `draft.py`) | app & matching page |
| `watchlist.json` | `[{"url": ..., "title": ...}]` | matching page | worker |
| `dates.json` | `{url: {"hash": "...", "last_checked": "..."}}` | worker | worker |
| `alerts.json` | `[{"url": ..., "type": ..., "message": ..., "timestamp": ...}]` | worker | app |

## 5. Matching rules

- Match % = satisfied requirements ÷ all requirements × 100.
- List a tender only if it scores 85% or more **and** no mandatory item is `Not satisfied`.
- Show a warning if a mandatory item is `Missing` or `Needs verification`.
- Code compares `turnover` and `experience` numerically (unparseable/null values → `Needs verification`).
- Code checks `certificate` presence and expiry (`expires >= today`; expired → `Not satisfied`).
- The AI judges only `similar_work` (if unsure, use `Needs verification`). `other` is marked `Needs verification`.

## 6. Tasks

### Setup (everyone, Sunday night)
- [ ] Create the GitHub repo and folders
- [ ] `pip install pymupdf streamlit tavily-python "apscheduler<4" requests google-genai`
- [ ] Set `GEMINI_API_KEY` and `TAVILY_API_KEY` as environment variables
- [ ] Download 3 tender PDFs with selectable text

### Person A: extraction
- [ ] `llm.py`: `gemini-2.5-flash` with JSON mode (`response_mime_type='application/json'`) and retry/fallback parsing
- [ ] `extract.py`: chunked pages with `[Page N]` markers, normalizing monetary values to integer INR
- [ ] Ask for fixed `type` requirements (`turnover`, `experience`, `certificate`, `similar_work`, `other`) as JSON
- [ ] Check each quoted clause exists on its page after normalizing whitespace, case, and hyphens
- **Done when:** all 3 PDFs give correct requirements, checked by hand.

### Person B: matching and drafting
- [ ] Write `company.json` and `storage.py` (atomic writes via temp file + `os.replace`, auto-create missing `data/*.json` defaults)
- [ ] `match.py`: rules for `turnover`, `experience`, `certificate` (including expiry), `similar_work` (AI), and `other` (`Needs verification`)
- [ ] Save reports, drafts, checklists, and approvals (`approved_by`, `approved_at`) to `results.json`
- [ ] `draft.py`: checklist and proposal using only company data
- **Done when:** a failed mandatory item never appears on the matching page.

### Person C: screens, search and worker
- [ ] `app.py`: upload, report, alerts, proposal, approval (save `approved_by` and `approved_at` to `results.json`)
- [ ] `pages/matches.py`: score, list and save choices to `watchlist.json`
- [ ] `discover.py`: query from company profile, pass `include_domains=['gov.in', 'nic.in']` to Tavily and post-filter `.gov.in` / `.nic.in` hostnames
- [ ] `worker.py`: run at start, then every 6 hours
- [ ] Check watched pages by hashing visible text (HTML tags stripped) into `dates.json`, and report pages that fail to load
- **Done when:** changing a date on a test page creates an alert.

### Person D: presentation
- [ ] Slides: problem, solution, flow, architecture, demo, future work
- [ ] Demo video and script
- [ ] State clearly what is simulated

## 7. Schedule

| When | Goal |
| --- | --- |
| Sun night | Setup, data formats, first AI call |
| Mon morning | Extraction on 1 PDF, matching and screens on sample data |
| Mon afternoon | All 3 PDFs, matching page, proposal draft |
| Mon night | First full run: upload to proposal |
| Tue morning | Search, worker, alerts, approval |
| Tue 2 PM | Feature freeze |
| Tue evening | Test, README, video, slides |
| Tue 9 PM | Submit |

If Monday night's run fails, fix it before starting search or the worker.

## 8. Tests before submitting

- [ ] 6 of 6 satisfied: listed at 100%
- [ ] 5 of 6 satisfied (83%): not listed
- [ ] 9 of 10 with the failed item mandatory: not listed
- [ ] A ticked tender stays ticked after reload
- [ ] The same search run twice adds no duplicate links
- [ ] No internet: the worker records a failure and keeps running
- [ ] No API keys in the repo

For the no-internet test, wrap the search call in `try`/`except`. For the page-change test, serve a test page with `python -m http.server`.

## 9. Fallbacks

| Problem | Fallback |
| --- | --- |
| AI or search limit reached | Use saved results and say so |
| Out of time | Drop the mock portal and corrigendum comparison first, then live search |
| Tender page cannot be read | Show "Check manually" with the link |
