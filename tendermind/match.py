"""Requirement matching against company profile and tender eligibility scoring."""

from __future__ import annotations

from datetime import date
import re
from typing import Any

from llm import ask_llm_json
from storage import load_json

VALID_STATUSES = ("Satisfied", "Not satisfied", "Missing", "Needs verification", "Check manually")

SIMILAR_WORK_PROMPT = """You are checking whether a company satisfies a tender's similar-work requirement.
Use ONLY the company facts provided below. Do NOT assume or invent capabilities.
If the company records are insufficient or ambiguous, return "Needs verification".

Requirement clause:
{clause}

Company business: {business}
Company past projects:
{projects}

Return ONLY a JSON object with keys:
- "status": one of "Satisfied", "Not satisfied", "Needs verification"
- "reason": brief 1-sentence explanation
"""


def _evaluate_numeric(company_val: Any, req_val: Any) -> str:
    if company_val is None:
        return "Missing"
    if req_val is None:
        return "Needs verification"
    if isinstance(company_val, bool) or isinstance(req_val, bool):
        return "Needs verification"
    try:
        c_num = float(company_val)
        r_num = float(req_val)
    except (TypeError, ValueError):
        return "Needs verification"
    return "Satisfied" if c_num >= r_num else "Not satisfied"


def _normalize_cert_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _evaluate_certificate(
    req_val: Any,
    certificates: Any,
    today: date,
) -> str:
    target = _normalize_cert_name(str(req_val or ""))
    if not target:
        return "Needs verification"
    if not certificates or not isinstance(certificates, list):
        return "Missing"

    fallback_status: str | None = None
    for cert in certificates:
        if not isinstance(cert, dict):
            continue
        name = _normalize_cert_name(str(cert.get("name", "")))
        if not name:
            continue
        if target == name:
            expires_raw = cert.get("expires")
            if not expires_raw:
                fallback_status = fallback_status or "Needs verification"
                continue
            try:
                expires_date = date.fromisoformat(str(expires_raw).strip())
            except ValueError:
                fallback_status = fallback_status or "Needs verification"
                continue
            if expires_date >= today:
                return "Satisfied"
            fallback_status = "Not satisfied"

    return fallback_status or "Missing"


def _evaluate_similar_work(clause: str, company: dict[str, Any]) -> str:
    projects = company.get("past_projects")
    if not projects:
        return "Missing"

    projects_text = "\n".join(f"- {p}" for p in projects)
    prompt = SIMILAR_WORK_PROMPT.format(
        clause=clause,
        business=company.get("business", "Not specified"),
        projects=projects_text,
    )
    try:
        result = ask_llm_json(prompt)
    except Exception:
        return "Needs verification"

    status = str(result.get("status", "")).strip() if isinstance(result, dict) else ""
    if status in ("Satisfied", "Not satisfied", "Needs verification"):
        return status
    return "Needs verification"


def evaluate_requirement(
    req: dict[str, Any],
    company: dict[str, Any],
    today: date | None = None,
) -> dict[str, Any]:
    """Evaluate a single requirement against the company profile."""
    check_date = today or date.today()
    req_type = str(req.get("type", "other")).strip().lower()

    if req.get("verified") is False:
        status = "Check manually" if req_type == "other" else "Needs verification"
    elif req_type == "turnover":
        status = _evaluate_numeric(company.get("turnover"), req.get("value"))
    elif req_type == "experience":
        status = _evaluate_numeric(company.get("experience_years"), req.get("value"))
    elif req_type == "certificate":
        status = _evaluate_certificate(
            req.get("value"),
            company.get("certificates"),
            check_date,
        )
    elif req_type == "similar_work":
        status = _evaluate_similar_work(str(req.get("text", "")), company)
    else:
        status = "Check manually"

    evaluated = dict(req)
    evaluated["status"] = status
    return evaluated


def match_requirements(
    requirements: list[dict[str, Any]],
    company: dict[str, Any] | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Evaluate all requirements for a tender and return the annotated report."""
    if company is None:
        company = load_json("company.json", {})
    return [evaluate_requirement(req, company, today=today) for req in requirements]


def score_report(report: list[dict[str, Any]]) -> dict[str, Any]:
    """Calculate match percentage, listing eligibility, and mandatory warnings."""
    scorable = [
        item
        for item in report
        if str(item.get("type", "")).strip().lower() != "other"
        and item.get("status") != "Check manually"
    ]
    total = len(scorable)
    satisfied = sum(1 for item in scorable if item.get("status") == "Satisfied")
    score = round((satisfied / total) * 100, 1) if total > 0 else 0.0

    mandatory_failed = any(
        bool(item.get("mandatory")) and item.get("status") == "Not satisfied"
        for item in report
    )
    mandatory_warning = any(
        bool(item.get("mandatory"))
        and item.get("status") in ("Missing", "Needs verification", "Check manually")
        for item in report
    )
    listed = (total > 0) and (score >= 85.0) and (not mandatory_failed)

    return {
        "score": score,
        "satisfied": satisfied,
        "total": total,
        "listed": listed,
        "mandatory_failed": mandatory_failed,
        "mandatory_warning": mandatory_warning,
    }
