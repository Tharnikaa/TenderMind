"""Requirement matching against company profile and tender eligibility scoring."""

from __future__ import annotations

from datetime import date
import re
from typing import Any

from llm import ask_llm_json
from storage import load_json, save_json

QUALIFYING_SCORE_THRESHOLD = 75.0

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


_COMPLIANCE_DOC_ALIASES: list[tuple[tuple[str, ...], str]] = [
    (("pan", "permanentaccountnumber"), "pan_card"),
    (("gst", "gstin", "goodsservicetax"), "gst_certificate"),
    (("epf", "epfo", "providentfund"), "epfo_registration"),
    (("esi", "esic"), "esic_registration"),
    (("solvency",), "solvency_certificate"),
    (("profitloss", "balancesheet", "auditedfinancial", "financialstatement"), "audited_financial_statements_5yr"),
    (("turnovercertificate", "caturnover"), "ca_turnover_certificate"),
    (("26as", "form26as"), "form_26as"),
    (("completioncertificate", "workorder"), "previous_work_orders_completion_certs"),
    (("contractorregistration", "pwd", "cpwd", "mes"), "govt_contractor_registration_cert"),
    (("companyregistration", "incorporation", "cin"), "company_registration_certificate"),
    (("litigation", "debarment", "blacklist"), "litigation_debarment_declaration"),
]


def _check_compliance_and_profile(target: str, company: dict[str, Any]) -> str | None:
    """Check compliance_documents and structured company fields for a normalized cert name."""
    comp_docs = company.get("compliance_documents") or {}
    if isinstance(comp_docs, dict):
        matched_keys: list[str] = []
        for keywords, doc_key in _COMPLIANCE_DOC_ALIASES:
            if any(kw in target for kw in keywords):
                matched_keys.append(doc_key)
        if matched_keys and any(bool(comp_docs.get(k)) for k in matched_keys):
            return "Satisfied"

    if "pan" in target and company.get("pan"):
        return "Satisfied"
    if "gst" in target and company.get("gstin"):
        return "Satisfied"
    if "solvency" in target and company.get("solvency_amount"):
        return "Satisfied"
    if any(kw in target for kw in ("pwd", "cpwd", "contractorregistration")):
        reg = company.get("govt_contractor_registration") or {}
        if isinstance(reg, dict) and reg.get("registered"):
            return "Satisfied"

    prev_projects = company.get("previous_projects") or []
    if isinstance(prev_projects, list) and prev_projects:
        if "completion" in target and any(
            isinstance(p, dict) and p.get("completion_certificate_doc_id") for p in prev_projects
        ):
            return "Satisfied"
        if "performance" in target and any(
            isinstance(p, dict) and p.get("performance_certificate_doc_id") for p in prev_projects
        ):
            return "Satisfied"

    return None


def _evaluate_certificate(
    req_val: Any,
    certificates: Any,
    today: date,
    company: dict[str, Any] | None = None,
) -> str:
    target = _normalize_cert_name(str(req_val or ""))
    if not target:
        return "Needs verification"

    fallback_status: str | None = None
    if isinstance(certificates, list):
        for cert in certificates:
            if not isinstance(cert, dict):
                continue
            name = _normalize_cert_name(str(cert.get("name", "")))
            if not name:
                continue
            is_match = (target == name) or (
                len(target) >= 4 and len(name) >= 4 and (target in name or name in target)
            )
            if is_match:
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

    if fallback_status == "Not satisfied":
        return "Not satisfied"

    if company:
        compliance_status = _check_compliance_and_profile(target, company)
        if compliance_status:
            return compliance_status

    if not certificates and not (company and (company.get("compliance_documents") or company.get("pan") or company.get("gstin"))):
        return "Missing"

    return fallback_status or "Missing"


def _evaluate_similar_work(clause: str, company: dict[str, Any]) -> str:
    prev_projects = company.get("previous_projects")
    past_projects = company.get("past_projects")
    if not prev_projects and not past_projects:
        return "Missing"

    lines: list[str] = []
    if isinstance(prev_projects, list) and prev_projects:
        for p in prev_projects:
            if not isinstance(p, dict):
                continue
            certs = []
            if p.get("completion_certificate_name") or p.get("completion_certificate_doc_id"):
                certs.append(f"Completion Certificate: {p.get('completion_certificate_name') or 'On file'}")
            if p.get("performance_certificate_name") or p.get("performance_certificate_doc_id"):
                certs.append(f"Performance Certificate: {p.get('performance_certificate_name') or 'On file'}")
            cert_str = f" · {'; '.join(certs)}" if certs else ""
            lines.append(
                f"- {p.get('project_name', 'Project')} · Client: {p.get('client_name', 'N/A')} "
                f"· Value: INR {p.get('contract_value', 'N/A')} · Completed: {p.get('completion_date', 'N/A')} "
                f"· Status: {p.get('project_status', 'N/A')}{cert_str}"
            )
    else:
        lines = [f"- {p}" for p in (past_projects or [])]

    projects_text = "\n".join(lines)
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
    category = str(req.get("category", "")).strip().lower()
    subcategory = str(req.get("subcategory", "")).strip().lower()

    if req.get("verified") is False or req.get("validation_status") == "needs_review":
        status = "Check manually" if req_type == "other" else "Needs verification"
    elif req_type == "turnover" or (category == "financial" and "turnover" in subcategory):
        status = _evaluate_numeric(company.get("turnover"), req.get("value"))
    elif category == "financial" and "solvency" in subcategory and isinstance(req.get("value"), (int, float)):
        status = _evaluate_numeric(company.get("solvency_amount"), req.get("value"))
    elif req_type == "experience" or (
        category == "experience" and (req.get("unit") == "years" or subcategory in ("years_of_experience", "completion_experience")) and isinstance(req.get("value"), (int, float))
    ):
        status = _evaluate_numeric(company.get("experience_years"), req.get("value"))
    elif req_type == "certificate" or category == "registration" or subcategory == "technical_certifications":
        cert_target = req.get("value") or req.get("condition")
        status = _evaluate_certificate(
            cert_target,
            company.get("certificates"),
            check_date,
            company=company,
        )
    elif req_type == "similar_work" or (category == "experience" and subcategory in ("similar_work", "previous_projects")):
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


def re_evaluate_all_results(
    company: dict[str, Any] | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Re-evaluate all analysed tender reports in results.json against the company profile."""
    results: list[dict[str, Any]] = load_json("results.json", [])
    if not results:
        return results

    if company is None:
        company = load_json("company.json", {})

    updated_results: list[dict[str, Any]] = []
    changed = False
    for entry in results:
        if not isinstance(entry, dict) or not isinstance(entry.get("report"), list):
            updated_results.append(entry)
            continue
        old_report = entry["report"]
        new_report = match_requirements(old_report, company, today=today)
        if new_report != old_report:
            changed = True
        new_entry = dict(entry)
        new_entry["report"] = new_report
        updated_results.append(new_entry)

    if changed:
        save_json("results.json", updated_results)
    return updated_results


def is_deadline_passed(deadline: str | None, today: date | None = None) -> bool:
    """Return True if an ISO YYYY-MM-DD deadline is strictly before today."""
    if not deadline:
        return False
    try:
        deadline_date = date.fromisoformat(str(deadline).strip()[:10])
    except ValueError:
        return False
    return deadline_date < (today or date.today())


def score_report(
    report: list[dict[str, Any]],
    deadline: str | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Calculate match percentage, listing eligibility, deadline status, and mandatory warnings."""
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
    deadline_passed = is_deadline_passed(deadline, today=today)
    listed = (
        (total > 0)
        and (score >= QUALIFYING_SCORE_THRESHOLD)
        and (not mandatory_failed)
        and (not deadline_passed)
    )

    return {
        "score": score,
        "satisfied": satisfied,
        "total": total,
        "listed": listed,
        "mandatory_failed": mandatory_failed,
        "mandatory_warning": mandatory_warning,
        "deadline": deadline,
        "deadline_passed": deadline_passed,
    }
