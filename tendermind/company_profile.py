"""Structured Company Profile schema, normalization, and document-sync helpers."""

from __future__ import annotations

import re
import uuid
from datetime import date
from typing import Any

from match import re_evaluate_all_results
from storage import get_documents_dir, load_documents, now_ist_iso, save_json, upsert_document

BUSINESS_CONSTITUTION_OPTIONS: tuple[str, ...] = (
    "",
    "Proprietorship",
    "Partnership",
    "LLP",
    "Private Limited",
    "Public Limited",
    "PSU / Government",
    "Society / Trust",
    "Other",
)

BUSINESS_CATEGORY_OPTIONS: tuple[str, ...] = (
    "Civil & Infrastructure Works",
    "Electrical & Mechanical",
    "IT & Software Development",
    "Consulting & Advisory",
    "Supply & Trading",
    "Facility Management",
    "Telecom & Networking",
    "Healthcare & Medical Supplies",
    "Other",
)

PROJECT_CATEGORY_OPTIONS: tuple[str, ...] = (
    "Civil Works",
    "Electrical & Mechanical",
    "IT & Software",
    "Supply & Installation",
    "Consultancy",
    "Maintenance / AMC",
    "Other",
)

PROJECT_STATUS_OPTIONS: tuple[str, ...] = (
    "Completed",
    "Substantially Completed",
    "Commissioned",
    "Handed Over",
)

PAT_YEARS: tuple[str, ...] = (
    "FY 2021-22",
    "FY 2022-23",
    "FY 2023-24",
    "FY 2024-25",
    "FY 2025-26",
)

COMPLIANCE_DOCUMENT_ITEMS: tuple[dict[str, str], ...] = (
    {
        "key": "company_registration_certificate",
        "label": "Company registration certificate",
        "doc_type": "Company Registration Certificate",
    },
    {
        "key": "pan_card",
        "label": "PAN card",
        "doc_type": "PAN",
    },
    {
        "key": "gst_certificate",
        "label": "GST certificate",
        "doc_type": "GST Certificate",
    },
    {
        "key": "govt_contractor_registration_cert",
        "label": "Government contractor registration (if applicable)",
        "doc_type": "Government Contractor Registration",
    },
    {
        "key": "audited_financial_statements_5yr",
        "label": "Last 5 years' audited financial statements",
        "doc_type": "Audited Financial Statements",
    },
    {
        "key": "ca_turnover_certificate",
        "label": "CA-certified turnover certificate",
        "doc_type": "Turnover Certificate",
    },
    {
        "key": "solvency_certificate",
        "label": "Solvency certificate",
        "doc_type": "Solvency Certificate",
    },
    {
        "key": "form_26as",
        "label": "Form 26AS",
        "doc_type": "Form 26AS",
    },
    {
        "key": "epfo_registration",
        "label": "EPFO registration",
        "doc_type": "EPFO Registration",
    },
    {
        "key": "esic_registration",
        "label": "ESIC registration",
        "doc_type": "ESIC Registration",
    },
    {
        "key": "previous_work_orders_completion_certs",
        "label": "Previous project work orders and completion certificates",
        "doc_type": "Work Order / Completion Certificate",
    },
    {
        "key": "litigation_debarment_declaration",
        "label": "Litigation / debarment declaration",
        "doc_type": "Litigation / Debarment Declaration",
    },
)


def _to_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or val == "":
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


def _to_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or val == "":
            return default
        return int(float(val))
    except (TypeError, ValueError):
        return default


def normalize_company_profile(company: dict[str, Any] | None) -> dict[str, Any]:
    """Return a copy of company.json with all structured profile sections initialized."""
    raw = dict(company or {})

    # 1. Basic Information
    registered_address = str(raw.get("registered_address") or raw.get("address") or "").strip()
    raw["registered_address"] = registered_address
    raw["address"] = registered_address

    raw.setdefault("name", "")
    raw.setdefault("business_constitution", "")
    raw["year_of_establishment"] = _to_int(raw.get("year_of_establishment"), 0)
    raw["pan"] = str(raw.get("pan") or "").strip().upper()
    raw["gstin"] = str(raw.get("gstin") or "").strip().upper()

    cats = raw.get("business_category")
    if isinstance(cats, list):
        raw["business_category"] = [str(c).strip() for c in cats if str(c).strip()]
    elif isinstance(cats, str) and cats.strip():
        raw["business_category"] = [c.strip() for c in cats.split(",") if c.strip()]
    else:
        raw["business_category"] = []

    govt_reg = raw.get("govt_contractor_registration")
    if isinstance(govt_reg, dict):
        raw["govt_contractor_registration"] = {
            "registered": bool(govt_reg.get("registered", False)),
            "details": str(govt_reg.get("details") or "").strip(),
        }
    else:
        raw["govt_contractor_registration"] = {"registered": False, "details": ""}

    # 2. Financial Details
    raw["turnover_2023_24"] = _to_float(raw.get("turnover_2023_24"), 0.0)
    raw["turnover_2024_25"] = _to_float(raw.get("turnover_2024_25"), 0.0)
    raw["turnover_2025_26"] = _to_float(raw.get("turnover_2025_26"), 0.0)

    pat_raw = raw.get("pat_last_5_years")
    pat_normalized: dict[str, float] = {}
    if isinstance(pat_raw, dict):
        for fy in PAT_YEARS:
            pat_normalized[fy] = _to_float(pat_raw.get(fy), 0.0)
    elif isinstance(pat_raw, list):
        for idx, fy in enumerate(PAT_YEARS):
            pat_normalized[fy] = _to_float(pat_raw[idx] if idx < len(pat_raw) else 0.0, 0.0)
    else:
        for fy in PAT_YEARS:
            pat_normalized[fy] = 0.0
    raw["pat_last_5_years"] = pat_normalized

    raw["solvency_amount"] = _to_float(raw.get("solvency_amount"), 0.0)
    raw["max_annual_turnover_works_7yr"] = _to_float(raw.get("max_annual_turnover_works_7yr"), 0.0)
    raw["existing_project_commitments"] = _to_float(raw.get("existing_project_commitments"), 0.0)

    # 3. Previous Project Experience & 4. Current Projects
    prev_projects = raw.get("previous_projects")
    raw["previous_projects"] = prev_projects if isinstance(prev_projects, list) else []
    curr_projects = raw.get("current_projects")
    raw["current_projects"] = curr_projects if isinstance(curr_projects, list) else []

    # 5. Technical Capability
    tech = raw.get("technical_capability")
    if not isinstance(tech, dict):
        tech = {}
    raw["technical_capability"] = {
        "total_technical_personnel": _to_int(tech.get("total_technical_personnel"), 0),
        "qualified_engineers": _to_int(tech.get("qualified_engineers"), 0),
        "skilled_workforce": _to_int(tech.get("skilled_workforce"), 0),
        "available_machinery_equipment": str(tech.get("available_machinery_equipment") or "").strip(),
        "quality_safety_certifications": str(tech.get("quality_safety_certifications") or "").strip(),
    }

    # 6. Documents & Compliance
    comp_docs = raw.get("compliance_documents")
    raw["compliance_documents"] = comp_docs if isinstance(comp_docs, dict) else {}

    return raw


def sync_legacy_company_fields(company: dict[str, Any], *, current_year: int | None = None) -> dict[str, Any]:
    """Keep legacy keys (turnover, experience_years, business, address, past_projects) in sync."""
    updated = normalize_company_profile(company)
    yr = current_year or date.today().year

    # Sync address
    updated["address"] = updated["registered_address"]

    # Sync business description if categories are selected and business is empty
    if updated["business_category"] and not str(updated.get("business") or "").strip():
        updated["business"] = ", ".join(updated["business_category"])

    # Sync experience_years from year_of_establishment if valid
    yoe = _to_int(updated.get("year_of_establishment"), 0)
    if 1900 <= yoe <= yr:
        updated["experience_years"] = max(0, yr - yoe)

    # Sync turnover from latest non-zero annual turnover
    for key in ("turnover_2025_26", "turnover_2024_25", "turnover_2023_24"):
        val = _to_float(updated.get(key), 0.0)
        if val > 0:
            updated["turnover"] = int(val) if val.is_integer() else val
            break

    # Sync past_projects summary strings if structured previous_projects exist
    prev = updated.get("previous_projects") or []
    if prev:
        summaries: list[str] = []
        for proj in prev:
            if not isinstance(proj, dict):
                summaries.append(str(proj))
                continue
            pname = str(proj.get("project_name") or "Untitled Project").strip()
            client = str(proj.get("client_name") or "").strip()
            cval = _to_float(proj.get("contract_value"), 0.0)
            cdate = str(proj.get("completion_date") or "").strip()
            pstat = str(proj.get("project_status") or "").strip()
            parts = [pname]
            if client:
                parts.append(f"Client: {client}")
            if cval > 0:
                parts.append(f"Value: ₹{cval:,.0f}")
            if cdate:
                parts.append(f"Completed: {cdate}")
            if pstat:
                parts.append(pstat)
            summaries.append(" · ".join(parts))
        updated["past_projects"] = summaries

    return updated


def save_profile_pdf_to_vault(
    file_name: str,
    file_bytes: bytes,
    *,
    label: str,
    doc_type: str,
    verified: bool = True,
) -> dict[str, Any]:
    """Persist an uploaded PDF into data/documents and register it in documents.json."""
    doc_id = str(uuid.uuid4())
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", file_name or "document.pdf")
    if not safe_name.lower().endswith(".pdf"):
        safe_name = f"{safe_name}.pdf"
    dest = get_documents_dir() / f"{doc_id[:8]}_{safe_name}"
    dest.write_bytes(file_bytes)

    doc_entry: dict[str, Any] = {
        "id": doc_id,
        "label": label.strip(),
        "doc_type": doc_type.strip(),
        "file_name": file_name,
        "file_path": str(dest),
        "expires": None,
        "verified": bool(verified),
        "uploaded_at": now_ist_iso(),
    }
    upsert_document(doc_entry)
    return doc_entry


def add_previous_project(
    company: dict[str, Any],
    project: dict[str, Any],
) -> dict[str, Any]:
    """Append a structured previous project to company profile and sync legacy fields."""
    updated = normalize_company_profile(company)
    entry = {
        "id": str(project.get("id") or uuid.uuid4()),
        "project_name": str(project.get("project_name") or "").strip(),
        "client_name": str(project.get("client_name") or "").strip(),
        "project_category": str(project.get("project_category") or "").strip(),
        "contract_value": _to_float(project.get("contract_value"), 0.0),
        "completion_date": str(project.get("completion_date") or "").strip(),
        "project_status": str(project.get("project_status") or "Completed").strip(),
        "completion_certificate_doc_id": project.get("completion_certificate_doc_id"),
        "completion_certificate_name": project.get("completion_certificate_name"),
        "performance_certificate_doc_id": project.get("performance_certificate_doc_id"),
        "performance_certificate_name": project.get("performance_certificate_name"),
    }
    updated["previous_projects"].append(entry)
    return sync_legacy_company_fields(updated)


def remove_previous_project(company: dict[str, Any], project_id: str) -> dict[str, Any]:
    """Remove a previous project by id and sync legacy fields."""
    updated = normalize_company_profile(company)
    updated["previous_projects"] = [
        p for p in updated["previous_projects"] if str(p.get("id") or "") != project_id
    ]
    return sync_legacy_company_fields(updated)


def add_current_project(
    company: dict[str, Any],
    project: dict[str, Any],
) -> dict[str, Any]:
    """Append a structured current project to company profile."""
    updated = normalize_company_profile(company)
    entry = {
        "id": str(project.get("id") or uuid.uuid4()),
        "project_name": str(project.get("project_name") or "").strip(),
        "client_name": str(project.get("client_name") or "").strip(),
        "contract_value": _to_float(project.get("contract_value"), 0.0),
        "remaining_work_value": _to_float(project.get("remaining_work_value"), 0.0),
        "expected_completion_date": str(project.get("expected_completion_date") or "").strip(),
    }
    updated["current_projects"].append(entry)
    return updated


def remove_current_project(company: dict[str, Any], project_id: str) -> dict[str, Any]:
    """Remove a current project by id."""
    updated = normalize_company_profile(company)
    updated["current_projects"] = [
        p for p in updated["current_projects"] if str(p.get("id") or "") != project_id
    ]
    return updated


def attach_compliance_document(
    company: dict[str, Any],
    doc_key: str,
    doc_entry: dict[str, Any],
) -> dict[str, Any]:
    """Record an uploaded compliance PDF in company['compliance_documents']."""
    updated = normalize_company_profile(company)
    updated["compliance_documents"][doc_key] = {
        "doc_id": doc_entry.get("id"),
        "label": doc_entry.get("label"),
        "file_name": doc_entry.get("file_name") or doc_entry.get("label"),
        "file_path": doc_entry.get("file_path"),
        "uploaded_at": doc_entry.get("uploaded_at"),
    }
    return updated


def persist_company_profile(company: dict[str, Any]) -> dict[str, Any]:
    """Normalize, sync legacy keys, save company.json, and re-evaluate tender eligibility."""
    synced = sync_legacy_company_fields(company)
    save_json("company.json", synced)
    re_evaluate_all_results(synced)
    return synced


def get_compliance_completion_counts(company: dict[str, Any]) -> tuple[int, int]:
    """Return (uploaded_count, total_count) for the 12 compliance documents."""
    comp_docs = company.get("compliance_documents") or {}
    uploaded = sum(1 for item in COMPLIANCE_DOCUMENT_ITEMS if comp_docs.get(item["key"]))
    return uploaded, len(COMPLIANCE_DOCUMENT_ITEMS)
