"""Proposal and checklist drafting strictly grounded in company records."""

from __future__ import annotations

import json
from typing import Any

from llm import ask_llm_json
from storage import load_json

DRAFT_PROMPT = """You are drafting a bid submission checklist and cover proposal for a small business.
STRICT RULE: Use ONLY the company facts provided below. NEVER invent turnover figures, certificates,
project histories, or dates. If any required information is Missing or Needs verification,
explicitly flag it as "[MISSING / TO VERIFY: ...]" in both the checklist and the proposal.

Tender Title: {title}
Tender URL: {url}

Company Profile (JSON):
{company_json}

Evaluated Requirement Report (JSON):
{report_json}

Return ONLY a JSON object with these keys:
- "checklist": array of short action strings (flagging missing/unverified items clearly)
- "draft": markdown-formatted proposal letter/summary grounded strictly in the company profile
"""


def generate_draft_and_checklist(
    tender: dict[str, Any],
    company: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate a checklist and draft proposal for an evaluated tender."""
    if company is None:
        company = load_json("company.json", {})

    prompt = DRAFT_PROMPT.format(
        title=tender.get("title", "Untitled Tender"),
        url=tender.get("url", ""),
        company_json=json.dumps(company, indent=2),
        report_json=json.dumps(tender.get("report", []), indent=2),
    )
    result = ask_llm_json(prompt)
    if not isinstance(result, dict):
        raise ValueError("Draft LLM output must be a JSON object.")

    checklist = result.get("checklist", [])
    if not isinstance(checklist, list):
        checklist = [str(checklist)]

    draft = str(result.get("draft", "")).strip()
    return {
        "checklist": [str(item) for item in checklist],
        "draft": draft,
    }
