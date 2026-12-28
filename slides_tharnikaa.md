# TenderMind — Slides & Demo Script (Tharnikaa)

**Event:** OpenVerse ’26 · **Team:** Dynamites
**Covered Sections:**
1. Problem, Solution & Matching Logic (Slides)
2. PDF Extraction, Matching & Proposal Drafting (Demo Script)

---

## Part 1: Presentation Slides

### Slide 1: The Problem — Why Small Businesses Miss Government Tenders
- **Fragmented Discovery:** Tenders are scattered across dozens of central and state `.gov.in` / `.nic.in` portals.
- **Dense, 50–100+ Page PDFs:** Eligibility criteria (turnover, years of experience, ISO/GST/PAN certificates, similar work) are buried across multiple sections.
- **Zero Margin for Error:** Missing **one mandatory clause** or submitting an **expired certificate** leads to instant technical disqualification—wasting days of manual bid preparation.
- **Silent Corrigendums:** Deadlines and terms change on tender portals after download, and teams often miss updates.

> **Speaker Notes:** Small and mid-sized IT businesses spend hours manually reading 50-to-100-page government RFPs just to figure out if they even qualify. One missed mandatory clause—like a turnover threshold or an expired certificate—means automatic disqualification after days of effort.

---

### Slide 2: Our Solution — TenderMind
- **End-to-End Procurement Copilot** built for small businesses:
  1. **Discover:** Automatically searches `.gov.in` and `.nic.in` portals from the company profile.
  2. **Extract & Verify:** Reads selectable-text tender PDFs, extracts structured eligibility clauses, and verifies each quote against its exact page.
  3. **Match & Filter:** Evaluates every requirement deterministically where possible, uses AI only where needed, and enforces strict mandatory-item rules.
  4. **Watch & Alert:** Monitors chosen tender pages every 6 hours for content changes or load failures.
  5. **Draft & Approve:** Generates a grounded submission checklist and cover letter—never inventing credentials—and records human approval.

> **Speaker Notes:** TenderMind turns a multi-day manual screening process into a structured workflow. Crucially, it is designed to be auditable and safe: every extracted clause is verified on its claimed page, deterministic rules handle numbers and dates, and no proposal is ever finalized without human sign-off.

---

### Slide 3: Hybrid Matching Logic (`match.py`)
Why we don't let an LLM guess eligibility scores:

| Requirement Type | Evaluation Method | Rule |
| --- | --- | --- |
| `turnover` | **Deterministic (Code)** | Numeric comparison against `company.json` (`turnover >= value`); `null`/unparseable → `Needs verification` |
| `experience` | **Deterministic (Code)** | Numeric comparison (`experience_years >= value`); `null`/unparseable → `Needs verification` |
| `certificate` | **Deterministic (Code)** | Normalized name match + expiry check (`expires >= today`; expired → `Not satisfied`, absent → `Missing`) |
| `similar_work` | **AI (`ask_llm_json`)** | Judged strictly against `past_projects`; if ambiguous → `Needs verification` |
| `other` | **Human Review** | Marked `Check manually` (excluded from automated percentage) |

**Listing Gate:**
- `Match % = Satisfied ÷ Scorable Requirements × 100`
- A tender appears on **Matches** **only if**:
  - `Match % ≥ 85%` **AND**
  - **Zero** mandatory requirements are `Not satisfied`
- Mandatory items marked `Missing` or `Needs verification` trigger a visible warning banner.

> **Speaker Notes:** Our matching engine is intentionally hybrid. Numbers like turnover in INR and years of experience, plus certificate expiry dates, are checked deterministically in Python—so there is zero LLM math hallucination. Gemini is only called for semantic `similar_work` matching against past projects. Even if a tender scores 90%, a single failed mandatory item immediately blocks it from the Matches list.

---

### Slide 4: Grounded Proposal Drafting & Human-in-the-Loop (`draft.py`)
- **Zero-Hallucination Drafting:** `draft.py` generates the submission checklist and technical cover letter using **only** `company.json` and the evaluated report.
- **Explicit Gap Flagging:** Any `Missing` or `Needs verification` requirement is flagged inline as `[MISSING / TO VERIFY: ...]` instead of fabricating capabilities.
- **Mandatory Human Approval:** Re-generating a draft clears any previous approval; a team member must explicitly enter their name and click **Approve Draft**, saving `approved_by` and `approved_at` (IST) to `results.json`.

> **Speaker Notes:** When drafting a proposal, hallucinating a certificate or turnover figure is unacceptable. Our drafter is strictly grounded in `company.json`, highlights every missing item in the checklist, and requires explicit human sign-off before the bid package is marked approved.

---

## Part 2: Live Demo Script (PDF Extraction, Matching & Proposal Drafting)

**Setup before recording:**
- Open terminal in `tendermind/` and run `streamlit run app.py`.
- Have `tendermind/data/tender_tnpsc_587.pdf` (6 pages, fast) and `tendermind/data/company.json` ready.

### Step 1: Company Profile (20 sec)
- Navigate to **Company Profile** in the sidebar.
- Point out `Sample Tech Pvt Ltd` (Tamil Nadu, ₹80,00,000 turnover, 4 years experience, valid `ISO 9001` expiring `2027-06-30`, 2 past projects).

### Step 2: Upload PDF & Extract Requirements (45 sec)
- Navigate to **Tenders**.
- Select a discovered tender URL (or enter `https://tnpsc.gov.in/Document/english/Tender/Tender_No_587.pdf`) and title, upload `tender_tnpsc_587.pdf`, and click **Extract & Match Requirements**.
- Explain while spinning: PyMuPDF extracts text with `[Page N]` markers, Gemini extracts typed requirements (`turnover`, `experience`, `certificate`, `similar_work`, `other`) with INR normalization, and Python verifies every quoted clause appears on its claimed page.

### Step 3: Inspect Eligibility Report & Matching Rules (45 sec)
- Navigate to **Eligibility Report**.
- Show the **Match Score**, **Satisfied count**, **Listing Status**, and the **Mandatory Failed / Warning** banners.
- Scroll through 2–3 requirement cards:
  - Point out a `turnover` item (`Satisfied`, `Verified on page`).
  - Point out an `experience` or `certificate` item (`Not satisfied` / `Missing`) explaining why it failed deterministically and why the tender is excluded from **Matches**.

### Step 4: Grounded Proposal Drafting & Human Approval (45 sec)
- Navigate to **Proposal & Approval**.
- Click **Generate Draft & Checklist**.
- Show the **Document Checklist** on the left (explicitly flagging missing/unverified items) and the **Technical Cover Letter Draft** on the right (grounded strictly in `company.json`).
- Enter `Tharnikaa` in **Approver Name**, click **Approve Draft**, and show the saved `Approved by Tharnikaa at <timestamp>` confirmation.
