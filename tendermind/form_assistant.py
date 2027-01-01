"""AI-powered Tender Application Form Filling Assistant for TenderMind.

Provides:
- Company document structured fact extraction (marked unverified until human review).
- Fillable AcroForm PDF widget detection & non-fillable PDF field extraction (PyMuPDF + Gemini).
- Intelligent mapping across company.json, extracted document facts, and tender context,
  including transparent financial calculations (e.g., average turnover).
- Tender-specific grounded draft response generation (explicitly labeled as AI drafts).
- Missing information detection explaining what value/document is needed.
- Deterministic validation and human-approval safety gates.
- Actual fillable PDF population (separate copy preserving original) plus copy-ready exports.
"""

from __future__ import annotations

import csv
import io
import json
import re
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import pymupdf

from extract import chunk_pages, read_pdf_pages, verify_clause_on_page
from llm import ask_llm_json
from storage import (
    get_form_session_by_id,
    load_documents,
    load_json,
    now_ist_iso,
    save_json,
    upsert_form_session,
)

FORM_SECTIONS: tuple[str, ...] = (
    "Company Details",
    "Registration and Certifications",
    "Financial Details",
    "Past Experience",
    "Technical Capabilities",
    "Tender-Specific Questions",
    "Declarations and Undertakings",
    "Supporting Documents",
)

VALID_FIELD_TYPES = {
    "text",
    "textarea",
    "number",
    "currency_inr",
    "date",
    "gstin",
    "pan",
    "email",
    "phone",
    "dropdown",
    "checkbox",
    "radio",
    "table",
    "file_upload",
    "declaration",
    "other",
}

DOC_FACT_EXTRACTION_PROMPT = """You are extracting structured company facts from an uploaded business document
(e.g., GST/PAN/CIN/Udyam certificate, audited balance sheet, CA turnover certificate, work order,
completion certificate, or capability profile).

Read the pages below (marked with [Page N]) and return a JSON array of extracted fact objects.
Each object MUST have these exact keys:
- "field": short label (e.g., "GSTIN", "PAN", "CIN", "Udyam Number", "FY 2024-25 Turnover", "Net Worth", "Registered Address", "Email", "Phone", "Certificate Name", "Expiry Date", "Project Name", "Client Name", "Contract Value", "Completion Year")
- "value": exact value as printed in the document (for monetary amounts include numeric INR if clear)
- "page": integer page number from [Page N]
- "confidence": "High" | "Medium" | "Low"
- "expires": "YYYY-MM-DD" if an expiry date appears for this fact, else null

Return ONLY a JSON array. Never invent or infer missing facts.

Document label: {doc_label}
Document type: {doc_type}

Document pages:
{pages_text}
"""

FIELD_EXTRACTION_PROMPT = """You are extracting fillable application form fields from an Indian government tender form document.
Read the pages below (marked with [Page N]) and return a JSON array of field objects.

Each object MUST have these exact keys:
- "label": exact field label as printed in the form
- "section": MUST be one of: "Company Details", "Registration and Certifications", "Financial Details", "Past Experience", "Technical Capabilities", "Tender-Specific Questions", "Declarations and Undertakings", "Supporting Documents"
- "page": integer page number from [Page N]
- "field_type": one of "text", "textarea", "number", "currency_inr", "date", "gstin", "pan", "email", "phone", "dropdown", "checkbox", "radio", "table", "file_upload", "declaration", "other"
- "required": boolean (true if mandatory/required, false if optional)
- "description": brief hint or format requirement printed on the form (or "")
- "max_length": integer character limit if printed, else null

Return ONLY a JSON array. If a chunk has no fillable fields, return [].

Form pages:
{pages_text}
"""

GROUNDED_MAPPING_PROMPT = """You are filling remaining tender application form fields using ONLY the verified company profile
and extracted document facts below.
STRICT RULE: NEVER invent PAN, GSTIN, CIN, Udyam, bank details, IFSC, DSC serial numbers, email addresses,
phone numbers, addresses, turnover figures, dates, or certificates. If the value is NOT explicitly present
in the provided data, set "value" to "" and "status" to "Information Required".

Company Profile (JSON):
{company_json}

Extracted Document Facts (JSON):
{facts_json}

Tender Context (JSON):
{tender_json}

Fields to map (JSON array of objects with field_id, label, section, field_type):
{fields_json}

Return ONLY a JSON array where each item has:
- "field_id": matching input field_id
- "value": string value copied/composed strictly from provided facts (or "" if missing)
- "status": "Mapped" | "Needs verification" | "Information Required"
- "confidence": "High" | "Medium" | "Low"
- "source_ref": short source description (e.g., "company.json" or document name + page)
"""

FIELD_DRAFT_PROMPT = """You are drafting a concise, professional response for a single tender application form field.
STRICT RULE: Use ONLY the verified company facts and extracted document facts below.
NEVER fabricate project experience, certificates, financial figures, or legal declarations.
If any detail needed for a complete answer is missing, explicitly write "[TO VERIFY: ...]" inside the draft.

Field Label: {label}
Section: {section}
Field Description/Instructions: {description}

Tender Context (JSON):
{tender_json}

Company Profile (JSON):
{company_json}

Extracted Document Facts (JSON):
{facts_json}

Return ONLY a JSON object with:
- "draft": the proposed draft response text
- "missing_notes": array of short strings listing any missing details the user must verify or supply
"""

_PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^[+]?[0-9\-\s]{7,15}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_SENSITIVE_LABEL_MARKERS = (
    "pan",
    "gst",
    "gstin",
    "cin",
    "tan",
    "udyam",
    "bank",
    "account number",
    "ifsc",
    "dsc",
    "digital signature",
    "aadhaar",
    "email",
    "e-mail",
    "phone",
    "mobile",
    "telephone",
    "address",
    "pin code",
    "pincode",
)

_DOC_STOPWORDS = frozenset(
    {
        "upload", "attach", "attached", "copy", "of", "the", "a", "an",
        "file", "document", "doc", "proof", "self", "attested",
        "certificate", "cert", "registration",
    }
)


def _normalize_token(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def _significant_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", str(text or "").lower())
    return {w for w in words if w not in _DOC_STOPWORDS and len(w) > 1}


def _is_sensitive_field(label: str, field_type: str) -> bool:
    if field_type in ("pan", "gstin", "email", "phone", "declaration"):
        return True
    lowered = label.lower()
    return any(marker in lowered for marker in _SENSITIVE_LABEL_MARKERS)


def classify_section(label: str, field_type: str = "", raw_section: str = "") -> str:
    """Map a form field into one of the 8 canonical application sections."""
    if raw_section in FORM_SECTIONS:
        return raw_section
    low = f"{raw_section} {label}".lower()
    if field_type == "file_upload" or any(k in low for k in ("upload", "attach", "enclosure", "supporting doc")):
        return "Supporting Documents"
    if field_type == "declaration" or any(k in low for k in ("declaration", "undertaking", "affidavit", "blacklist", "debar")):
        return "Declarations and Undertakings"
    if any(k in low for k in ("turnover", "net worth", "financial", "balance sheet", "solvency", "emd", "bank", "ifsc", "profit")):
        return "Financial Details"
    if any(k in low for k in ("gst", "pan", "cin", "udyam", "msme", "iso", "registration", "certificate", "license", "pf", "esi")):
        return "Registration and Certifications"
    if any(k in low for k in ("experience", "past project", "similar work", "work order", "completion", "client")):
        return "Past Experience"
    if any(k in low for k in ("technical", "equipment", "capability", "methodology", "product", "service", "manpower", "architecture")):
        return "Technical Capabilities"
    if any(k in low for k in ("company", "bidder", "firm", "organization", "address", "email", "phone", "mobile", "state", "contact")):
        return "Company Details"
    return "Tender-Specific Questions"


def _missing_hint_for_field(label: str, field_type: str) -> tuple[str, str]:
    """Explain what is missing and which supporting document/detail is needed."""
    low = label.lower()
    if field_type == "pan" or "pan" in low:
        return "Company PAN is not present in your profile or approved documents.", "Upload PAN Card in Company Profile → Document Vault and extract/verify."
    if field_type == "gstin" or "gst" in low:
        return "GSTIN is not present in your profile or approved documents.", "Upload GST Registration Certificate in Document Vault."
    if "cin" in low:
        return "Corporate Identification Number (CIN) is missing.", "Upload Certificate of Incorporation in Document Vault."
    if "udyam" in low or "msme" in low:
        return "Udyam/MSME registration number is missing.", "Upload Udyam Registration Certificate in Document Vault."
    if "net worth" in low:
        return "Net worth figure is not supported by an uploaded financial statement.", "Upload Audited Balance Sheet or CA Net Worth Certificate."
    if "turnover" in low:
        return "Required financial-year turnover figure is missing.", "Upload CA Turnover Certificate or Audited Financial Statements."
    if "bank" in low or "ifsc" in low or "account" in low:
        return "Bank details are not stored in the profile for security.", "Enter verified bank details manually before approving."
    if "email" in low or "phone" in low or "mobile" in low or "address" in low:
        return "Contact/address detail is not yet recorded in Company Profile.", "Enter the official contact/address manually and optionally save to profile."
    if field_type == "file_upload":
        return f"No matching verified document found for '{label}'.", f"Upload the required document ({label}) in Company Profile → Document Vault."
    if field_type == "declaration":
        return "Legal declaration/undertaking requires explicit human confirmation.", "Review the clause carefully, confirm accuracy, and approve manually."
    return f"No verified value found for '{label}'.", "Enter the required information manually or upload a supporting document."


def extract_company_document_facts(
    pdf_source: str | Path | bytes,
    doc_meta: dict[str, Any],
) -> list[dict[str, Any]]:
    """Extract structured facts from a selectable-text PDF company document.

    Extracted facts are ALWAYS marked verified=False and approved=False until reviewed by a human.
    """
    pages = read_pdf_pages(pdf_source)
    if not any(p.get("text", "").strip() for p in pages):
        raise ValueError(
            "No selectable text found in this PDF (it may be scanned or blank). OCR is not installed in this environment."
        )

    chunks = chunk_pages(pages)
    facts: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    doc_label = str(doc_meta.get("label", "Document"))
    doc_type = str(doc_meta.get("doc_type", "Other"))

    for chunk in chunks:
        formatted = "\n\n".join(
            f"[Page {p['page']}]\n{p['text']}" for p in chunk if p["text"].strip()
        )
        if not formatted.strip():
            continue
        parsed = ask_llm_json(
            DOC_FACT_EXTRACTION_PROMPT.format(
                doc_label=doc_label,
                doc_type=doc_type,
                pages_text=formatted,
            )
        )
        if not isinstance(parsed, list):
            continue
        for raw in parsed:
            if not isinstance(raw, dict):
                continue
            fname = str(raw.get("field", "")).strip()
            fval = str(raw.get("value", "")).strip()
            if not fname or not fval:
                continue
            key = (_normalize_token(fname), _normalize_token(fval))
            if key in seen:
                continue
            seen.add(key)
            try:
                page_num = int(raw.get("page", 0))
            except (TypeError, ValueError):
                page_num = 0
            conf = str(raw.get("confidence", "Medium")).strip().title()
            if conf not in ("High", "Medium", "Low"):
                conf = "Medium"
            facts.append(
                {
                    "id": str(uuid.uuid4())[:8],
                    "field": fname,
                    "value": fval,
                    "document_name": doc_label,
                    "document_id": doc_meta.get("id"),
                    "page": page_num,
                    "confidence": conf,
                    "expires": str(raw.get("expires") or "").strip() or doc_meta.get("expires"),
                    "verified": False,
                    "approved": False,
                }
            )
    return facts


def _widget_to_field_type(widget_type: int) -> str:
    # PyMuPDF widget type constants: text=7, checkbox=2, radiobutton=5, combobox=3, listbox=4
    if widget_type == pymupdf.PDF_WIDGET_TYPE_CHECKBOX:
        return "checkbox"
    if widget_type == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
        return "radio"
    if widget_type in (pymupdf.PDF_WIDGET_TYPE_COMBOBOX, pymupdf.PDF_WIDGET_TYPE_LISTBOX):
        return "dropdown"
    return "text"


def extract_acroform_widgets(pdf_source: str | Path | bytes) -> list[dict[str, Any]]:
    """Inspect native fillable PDF AcroForm widgets using PyMuPDF."""
    if isinstance(pdf_source, (bytes, bytearray)):
        doc = pymupdf.open(stream=bytes(pdf_source), filetype="pdf")
    else:
        doc = pymupdf.open(str(pdf_source))

    fields: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    seq = 1
    try:
        for page_idx, page in enumerate(doc, start=1):
            widgets = page.widgets() or []
            for w in widgets:
                pdf_name = str(w.field_name or "").strip()
                if not pdf_name or pdf_name in seen_names:
                    continue
                seen_names.add(pdf_name)
                label = str(w.field_label or pdf_name).strip()
                ftype = _widget_to_field_type(w.field_type)
                fields.append(
                    {
                        "field_id": f"f_{seq:03d}",
                        "pdf_field_name": pdf_name,
                        "label": label,
                        "section": classify_section(label, ftype),
                        "page": page_idx,
                        "field_type": ftype,
                        "required": bool(w.field_flags & 2) if getattr(w, "field_flags", None) else True,
                        "description": "",
                        "max_length": int(w.text_maxlen) if getattr(w, "text_maxlen", 0) else None,
                        "source_label_verified": True,
                        "is_acroform": True,
                    }
                )
                seq += 1
    finally:
        doc.close()
    return fields


def extract_form_fields(pdf_source: str | Path | bytes) -> list[dict[str, Any]]:
    """Extract and normalize fillable application form fields from a selectable-text PDF."""
    pages = read_pdf_pages(pdf_source)
    if not any(p.get("text", "").strip() for p in pages):
        raise ValueError(
            "No selectable text found in this PDF (it may be scanned or blank). OCR is not supported."
        )

    page_map = {p["page"]: p["text"] for p in pages}
    chunks = chunk_pages(pages)
    fields: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    seq = 1

    for chunk in chunks:
        formatted = "\n\n".join(
            f"[Page {p['page']}]\n{p['text']}" for p in chunk if p["text"].strip()
        )
        if not formatted.strip():
            continue

        parsed = ask_llm_json(FIELD_EXTRACTION_PROMPT.format(pages_text=formatted))
        if not isinstance(parsed, list):
            continue

        for raw in parsed:
            if not isinstance(raw, dict):
                continue
            label = str(raw.get("label", "")).strip()
            if not label:
                continue
            raw_sec = str(raw.get("section", "")).strip()
            field_type = str(raw.get("field_type", "text")).strip().lower()
            if field_type not in VALID_FIELD_TYPES:
                field_type = "other"
            section = classify_section(label, field_type, raw_sec)
            dedupe_key = (_normalize_token(section), _normalize_token(label))
            if dedupe_key in seen_keys:
                continue
            seen_keys.add(dedupe_key)

            try:
                page_num = int(raw.get("page", 0))
            except (TypeError, ValueError):
                page_num = 0

            verified = verify_clause_on_page(label, page_map.get(page_num, ""))
            max_len = raw.get("max_length")
            try:
                max_len = int(max_len) if max_len is not None else None
            except (TypeError, ValueError):
                max_len = None

            fields.append(
                {
                    "field_id": f"f_{seq:03d}",
                    "pdf_field_name": None,
                    "label": label,
                    "section": section,
                    "page": page_num,
                    "field_type": field_type,
                    "required": bool(raw.get("required", True)),
                    "description": str(raw.get("description", "")).strip(),
                    "max_length": max_len,
                    "source_label_verified": verified,
                    "is_acroform": False,
                }
            )
            seq += 1

    return fields


def analyze_application_form(pdf_source: str | Path | bytes) -> dict[str, Any]:
    """Detect whether a PDF is fillable (AcroForm) and extract structured form fields."""
    acro_fields = extract_acroform_widgets(pdf_source)
    if acro_fields:
        return {
            "fields": acro_fields,
            "is_fillable_pdf": True,
            "form_format": "pdf_acroform",
        }
    text_fields = extract_form_fields(pdf_source)
    return {
        "fields": text_fields,
        "is_fillable_pdf": False,
        "form_format": "pdf_non_fillable",
    }


def _match_document_for_field(
    label: str,
    documents: list[dict[str, Any]],
    today: date,
) -> tuple[dict[str, Any] | None, str]:
    """Match a file_upload field against local document metadata with expiry checking."""
    norm_label = _normalize_token(label)
    field_tokens = _significant_tokens(label)
    if not norm_label or not documents:
        return None, "Missing"

    today_iso = today.isoformat()
    best_expired: dict[str, Any] | None = None

    for doc in documents:
        doc_label_raw = str(doc.get("label", ""))
        doc_type_raw = str(doc.get("doc_type", ""))
        doc_label = _normalize_token(doc_label_raw)
        doc_type = _normalize_token(doc_type_raw)
        candidates = [c for c in (doc_label, doc_type) if c]
        matched = any(c in norm_label or norm_label in c for c in candidates)
        if not matched and field_tokens:
            doc_tokens = _significant_tokens(f"{doc_label_raw} {doc_type_raw}")
            matched = bool(field_tokens & doc_tokens)
        if not matched:
            continue
        expires = str(doc.get("expires") or "").strip()
        if expires and _DATE_RE.match(expires) and expires < today_iso:
            best_expired = best_expired or doc
            continue
        if doc.get("verified"):
            return doc, "Mapped"
        return doc, "Needs verification"

    if best_expired is not None:
        return best_expired, "Expired"
    return None, "Missing"


def _collect_extracted_facts(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = []
    for doc in documents:
        for fact in doc.get("extracted_facts") or []:
            if isinstance(fact, dict):
                facts.append(fact)
    return facts


def _parse_inr_number(raw: Any) -> float | None:
    text = str(raw or "").replace(",", "").replace("₹", "").strip()
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*(crore|cr|lakh|lac)?", text, re.IGNORECASE)
    if not m:
        return None
    num = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit in ("crore", "cr"):
        num *= 10_000_000
    elif unit in ("lakh", "lac"):
        num *= 100_000
    return num


def _match_extracted_fact(
    label: str,
    facts: list[dict[str, Any]],
    today: date,
) -> dict[str, Any] | None:
    """Match a field label against extracted document facts, preferring approved facts."""
    field_tokens = _significant_tokens(label)
    if not field_tokens or not facts:
        return None

    today_iso = today.isoformat()
    matches: list[tuple[int, int, dict[str, Any]]] = []
    for fact in facts:
        ftokens = _significant_tokens(str(fact.get("field", "")))
        overlap = len(field_tokens & ftokens)
        if overlap == 0:
            continue
        approved_score = 1 if fact.get("approved") else 0
        matches.append((approved_score, overlap, fact))

    if not matches:
        return None
    matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
    best = matches[0][2]
    exp = str(best.get("expires") or "").strip()
    is_expired = bool(exp and _DATE_RE.match(exp) and exp < today_iso)
    status = "Expired" if is_expired else ("Mapped" if best.get("approved") else "Needs verification")
    return {
        "value": str(best.get("value", "")).strip(),
        "status": status,
        "source": "documents.json",
        "source_ref": f"{best.get('document_name', 'Document')} (p.{best.get('page', '?')})",
        "confidence": str(best.get("confidence", "Medium")),
        "attached_doc_id": best.get("document_id"),
        "calculation": None,
    }


def _compute_average_turnover(facts: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Calculate average turnover if >=2 FY turnover facts exist in documents."""
    turnover_entries: list[tuple[str, float, str]] = []
    for fact in facts:
        fname = str(fact.get("field", "")).lower()
        if "turnover" not in fname or "average" in fname:
            continue
        amount = _parse_inr_number(fact.get("value"))
        if amount is None:
            continue
        src = f"{fact.get('document_name', 'Doc')} p.{fact.get('page', '?')}"
        turnover_entries.append((str(fact.get("field")), amount, src))

    if len(turnover_entries) < 2:
        return None

    avg = round(sum(v for _, v, _ in turnover_entries) / len(turnover_entries), 2)
    parts = [f"{lbl}: ₹{val:,.0f} ({src})" for lbl, val, src in turnover_entries]
    formula = f"({' + '.join(f'{v:,.0f}' for _, v, _ in turnover_entries)}) / {len(turnover_entries)} = ₹{avg:,.0f}"
    return {
        "value": f"{avg:.0f}",
        "status": "Needs verification",
        "source": "calculated",
        "source_ref": "; ".join(parts),
        "confidence": "Medium",
        "attached_doc_id": None,
        "calculation": formula,
    }


def _deterministic_map(
    field: dict[str, Any],
    company: dict[str, Any],
    documents: list[dict[str, Any]],
    facts: list[dict[str, Any]],
    tender: dict[str, Any] | None,
    today: date,
) -> dict[str, Any] | None:
    label_low = field["label"].lower()
    ftype = field["field_type"]

    if ftype == "file_upload":
        doc, doc_status = _match_document_for_field(field["label"], documents, today)
        if doc is not None:
            return {
                "value": str(doc.get("label", "")),
                "status": doc_status,
                "source": "documents.json",
                "source_ref": str(doc.get("label", "Document Vault")),
                "confidence": "High" if doc.get("verified") else "Medium",
                "attached_doc_id": doc.get("id"),
                "calculation": None,
            }
        return None

    if "average" in label_low and "turnover" in label_low:
        calc = _compute_average_turnover(facts)
        if calc is not None:
            return calc

    # Exact deterministic mappings from company.json
    if any(k in label_low for k in ("company name", "bidder name", "name of bidder", "organization name", "firm name", "entity name")):
        val = str(company.get("name", "")).strip()
        if val:
            return {"value": val, "status": "Mapped", "source": "company.json", "source_ref": "company.json → name", "confidence": "High", "attached_doc_id": None, "calculation": None}

    if ftype == "pan" or (re.search(r"\bpan\b", label_low) and "company" not in label_low):
        val = str(company.get("pan", "")).strip()
        if val:
            return {"value": val, "status": "Mapped", "source": "company.json", "source_ref": "company.json → pan", "confidence": "High", "attached_doc_id": None, "calculation": None}

    if ftype == "gstin" or "gstin" in label_low or "gst no" in label_low or "gst number" in label_low:
        val = str(company.get("gstin", "")).strip()
        if val:
            return {"value": val, "status": "Mapped", "source": "company.json", "source_ref": "company.json → gstin", "confidence": "High", "attached_doc_id": None, "calculation": None}

    if "constitution" in label_low or "legal status" in label_low or "type of firm" in label_low:
        val = str(company.get("business_constitution", "")).strip()
        if val:
            return {"value": val, "status": "Mapped", "source": "company.json", "source_ref": "company.json → business_constitution", "confidence": "High", "attached_doc_id": None, "calculation": None}

    if "year of establishment" in label_low or "incorporation year" in label_low:
        yoe = company.get("year_of_establishment")
        if yoe and int(yoe) > 0:
            return {"value": str(int(yoe)), "status": "Mapped", "source": "company.json", "source_ref": "company.json → year_of_establishment", "confidence": "High", "attached_doc_id": None, "calculation": None}

    if "registered address" in label_low or (label_low.strip() == "address" or "office address" in label_low):
        val = str(company.get("registered_address") or company.get("address") or "").strip()
        if val:
            return {"value": val, "status": "Mapped", "source": "company.json", "source_ref": "company.json → registered_address", "confidence": "High", "attached_doc_id": None, "calculation": None}

    if "solvency" in label_low and company.get("solvency_amount"):
        val = float(company["solvency_amount"])
        if val > 0:
            return {"value": f"{val:.0f}" if val.is_integer() else str(val), "status": "Mapped", "source": "company.json", "source_ref": "company.json → solvency_amount", "confidence": "High", "attached_doc_id": None, "calculation": None}

    if "turnover" in label_low and "average" not in label_low and company.get("turnover") is not None:
        return {
            "value": str(company["turnover"]),
            "status": "Mapped",
            "source": "company.json",
            "source_ref": "company.json → turnover",
            "confidence": "High",
            "attached_doc_id": None,
            "calculation": None,
        }

    if ("experience" in label_low or "years of" in label_low) and company.get("experience_years") is not None:
        return {
            "value": str(company["experience_years"]),
            "status": "Mapped",
            "source": "company.json",
            "source_ref": "company.json → experience_years",
            "confidence": "High",
            "attached_doc_id": None,
            "calculation": None,
        }

    if any(k in label_low for k in ("state", "registered state")) and "statement" not in label_low:
        val = str(company.get("state", "")).strip()
        if val:
            return {"value": val, "status": "Mapped", "source": "company.json", "source_ref": "company.json → state", "confidence": "High", "attached_doc_id": None, "calculation": None}

    if any(k in label_low for k in ("business", "sector", "nature of business", "line of business")):
        val = str(company.get("business", "")).strip()
        if val:
            return {"value": val, "status": "Mapped", "source": "company.json", "source_ref": "company.json → business", "confidence": "High", "attached_doc_id": None, "calculation": None}

    if any(k in label_low for k in ("past project", "similar work", "prior project")):
        projects = company.get("past_projects") or []
        if projects:
            return {
                "value": "; ".join(str(p) for p in projects),
                "status": "Needs verification",
                "source": "company.json",
                "source_ref": "company.json → past_projects",
                "confidence": "Medium",
                "attached_doc_id": None,
                "calculation": None,
            }

    if "iso" in label_low or "certificate" in label_low:
        certs = company.get("certificates") or []
        today_iso = today.isoformat()
        for cert in certs:
            if not isinstance(cert, dict):
                continue
            cname = str(cert.get("name", "")).strip()
            if cname and _normalize_token(cname) in _normalize_token(field["label"]):
                expires = str(cert.get("expires") or "").strip()
                if expires and _DATE_RE.match(expires) and expires < today_iso:
                    return {
                        "value": f"{cname} (expired {expires})",
                        "status": "Expired",
                        "source": "company.json",
                        "source_ref": "company.json → certificates",
                        "confidence": "High",
                        "attached_doc_id": None,
                        "calculation": None,
                    }
                return {
                    "value": f"{cname} (valid until {expires})" if expires else cname,
                    "status": "Mapped",
                    "source": "company.json",
                    "source_ref": "company.json → certificates",
                    "confidence": "High",
                    "attached_doc_id": None,
                    "calculation": None,
                }

    # Check extracted facts from uploaded company documents.
    fact_match = _match_extracted_fact(field["label"], facts, today)
    if fact_match is not None:
        return fact_match

    if tender:
        if "tender id" in label_low and tender.get("tender_id"):
            return {
                "value": str(tender["tender_id"]),
                "status": "Mapped",
                "source": "tender",
                "source_ref": "Selected tender metadata",
                "confidence": "High",
                "attached_doc_id": None,
                "calculation": None,
            }
        if "tender title" in label_low and tender.get("title"):
            return {
                "value": str(tender["title"]),
                "status": "Mapped",
                "source": "tender",
                "source_ref": "Selected tender metadata",
                "confidence": "High",
                "attached_doc_id": None,
                "calculation": None,
            }

    return None


def map_fields_to_company(
    fields: list[dict[str, Any]],
    company: dict[str, Any] | None = None,
    documents: list[dict[str, Any]] | None = None,
    tender: dict[str, Any] | None = None,
    today: date | None = None,
    use_llm: bool = True,
) -> list[dict[str, Any]]:
    """Map extracted form fields to verified company records and extracted document facts."""
    company_data = company if company is not None else load_json("company.json", {})
    docs_data = documents if documents is not None else load_documents()
    facts_data = _collect_extracted_facts(docs_data)
    check_date = today or date.today()

    mapped: list[dict[str, Any]] = []
    llm_candidates: list[dict[str, Any]] = []

    for field in fields:
        normalized_field = dict(field)
        normalized_field["section"] = classify_section(
            str(field.get("label", "")),
            str(field.get("field_type", "")),
            str(field.get("section", "")),
        )
        requires_approval = _is_sensitive_field(
            normalized_field["label"],
            normalized_field["field_type"],
        ) or normalized_field["section"] in (
            "Financial Details",
            "Declarations and Undertakings",
        )
        normalized_field["requires_human_approval"] = requires_approval

        det = _deterministic_map(normalized_field, company_data, docs_data, facts_data, tender, check_date)
        if det is not None:
            mapped.append(
                {
                    **normalized_field,
                    **det,
                    "missing_reason": "",
                    "needed_document": "",
                    "is_ai_draft": False,
                    "user_decision": None,
                }
            )
            continue

        reason, needed_doc = _missing_hint_for_field(normalized_field["label"], normalized_field["field_type"])
        entry = {
            **normalized_field,
            "value": "",
            "status": "Information Required",
            "source": "none",
            "source_ref": "Not found",
            "confidence": "Low",
            "attached_doc_id": None,
            "calculation": None,
            "missing_reason": reason,
            "needed_document": needed_doc,
            "is_ai_draft": False,
            "user_decision": None,
        }
        mapped.append(entry)

        if not _is_sensitive_field(normalized_field["label"], normalized_field["field_type"]):
            llm_candidates.append(
                {
                    "field_id": normalized_field["field_id"],
                    "label": normalized_field["label"],
                    "section": normalized_field["section"],
                    "field_type": normalized_field["field_type"],
                }
            )

    if use_llm and llm_candidates:
        try:
            prompt = GROUNDED_MAPPING_PROMPT.format(
                company_json=json.dumps(company_data, indent=2),
                facts_json=json.dumps(facts_data, indent=2),
                tender_json=json.dumps(tender or {}, indent=2),
                fields_json=json.dumps(llm_candidates, indent=2),
            )
            llm_results = ask_llm_json(prompt)
            if isinstance(llm_results, list):
                by_id = {
                    str(item.get("field_id", "")): item
                    for item in llm_results
                    if isinstance(item, dict)
                }
                for entry in mapped:
                    suggestion = by_id.get(entry["field_id"])
                    if not suggestion:
                        continue
                    val = str(suggestion.get("value") or "").strip()
                    status = str(suggestion.get("status") or "").strip()
                    if val and status in ("Mapped", "Needs verification"):
                        entry["value"] = val
                        entry["status"] = "Needs verification" if status != "Mapped" else "Mapped"
                        entry["confidence"] = str(suggestion.get("confidence", "Medium")).title()
                        entry["source"] = "company.json"
                        entry["source_ref"] = str(suggestion.get("source_ref") or "AI-assisted from company records")
                        entry["missing_reason"] = ""
                        entry["needed_document"] = ""
        except Exception:
            pass

    return mapped


def generate_field_draft_response(
    field: dict[str, Any],
    company: dict[str, Any] | None = None,
    documents: list[dict[str, Any]] | None = None,
    tender: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate a grounded AI draft response for a tender-specific narrative field."""
    company_data = company if company is not None else load_json("company.json", {})
    docs_data = documents if documents is not None else load_documents()
    facts_data = _collect_extracted_facts(docs_data)

    prompt = FIELD_DRAFT_PROMPT.format(
        label=field.get("label", ""),
        section=field.get("section", ""),
        description=field.get("description", ""),
        tender_json=json.dumps(tender or {}, indent=2),
        company_json=json.dumps(company_data, indent=2),
        facts_json=json.dumps(facts_data, indent=2),
    )
    result = ask_llm_json(prompt)
    if not isinstance(result, dict):
        raise ValueError("AI draft response must be a JSON object.")
    return {
        "draft": str(result.get("draft", "")).strip(),
        "missing_notes": [str(x) for x in (result.get("missing_notes") or [])],
    }


def validate_form_fields(
    mapped_fields: list[dict[str, Any]],
    documents: list[dict[str, Any]] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Deterministically validate required fields, formats, and attached document expiry."""
    docs_by_id = {
        str(d.get("id", "")): d
        for d in (documents if documents is not None else load_documents())
        if d.get("id")
    }
    today_iso = (today or date.today()).isoformat()
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    for field in mapped_fields:
        fid = str(field.get("field_id", ""))
        label = str(field.get("label", fid))
        ftype = str(field.get("field_type", "text"))
        required = bool(field.get("required", True))
        value = str(field.get("value") or "").strip()
        status = str(field.get("status") or "Information Required")

        if ftype == "file_upload":
            doc_id = str(field.get("attached_doc_id") or "").strip()
            doc = docs_by_id.get(doc_id) if doc_id else None
            if doc is not None:
                expires = str(doc.get("expires") or "").strip()
                if expires and _DATE_RE.match(expires) and expires < today_iso:
                    errors.append({"field_id": fid, "label": label, "message": f"Attached document expired on {expires}."})
                elif not doc.get("verified"):
                    warnings.append({"field_id": fid, "label": label, "message": "Attached document is not marked verified."})
            elif required:
                errors.append({"field_id": fid, "label": label, "message": "Required supporting document is missing."})
            continue

        if required and not value:
            errors.append({"field_id": fid, "label": label, "message": "Required field is empty."})
            continue

        if not value:
            continue

        if status == "Expired":
            errors.append({"field_id": fid, "label": label, "message": "Referenced certificate or value is expired."})
        elif status in ("Needs verification", "AI Draft"):
            warnings.append({"field_id": fid, "label": label, "message": "Please verify/approve this value before portal entry."})
        elif status == "Rejected":
            errors.append({"field_id": fid, "label": label, "message": "Field was rejected and needs correction."})

        if ftype == "pan" and not _PAN_RE.match(value.upper()):
            errors.append({"field_id": fid, "label": label, "message": "Invalid PAN format (expected AAAAA9999A)."})
        elif ftype == "gstin" and not _GSTIN_RE.match(value.upper()):
            errors.append({"field_id": fid, "label": label, "message": "Invalid GSTIN format (15 characters)."})
        elif ftype == "email" and not _EMAIL_RE.match(value):
            errors.append({"field_id": fid, "label": label, "message": "Invalid email format."})
        elif ftype == "phone" and not _PHONE_RE.match(value):
            errors.append({"field_id": fid, "label": label, "message": "Invalid phone number format."})
        elif ftype == "date" and not _DATE_RE.match(value):
            warnings.append({"field_id": fid, "label": label, "message": "Use YYYY-MM-DD date format for consistency."})
        elif ftype in ("number", "currency_inr"):
            cleaned = value.replace(",", "").replace("₹", "").strip()
            try:
                float(cleaned)
            except ValueError:
                errors.append({"field_id": fid, "label": label, "message": "Expected a numeric value."})

        max_len = field.get("max_length")
        if isinstance(max_len, int) and max_len > 0 and len(value) > max_len:
            errors.append({"field_id": fid, "label": label, "message": f"Exceeds max length ({len(value)}/{max_len})."})

    total = len(mapped_fields)
    filled = sum(1 for f in mapped_fields if str(f.get("value") or "").strip())
    completion_pct = round((filled / total) * 100, 1) if total > 0 else 0.0

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "total": total,
            "filled": filled,
            "completion_pct": completion_pct,
            "mapped": sum(1 for f in mapped_fields if f.get("status") in ("Mapped", "Approved")),
            "needs_verification": sum(1 for f in mapped_fields if f.get("status") in ("Needs verification", "AI Draft")),
            "missing": sum(1 for f in mapped_fields if f.get("status") in ("Missing", "Information Required")),
            "expired": sum(1 for f in mapped_fields if f.get("status") == "Expired"),
        },
    }


def create_form_session(
    tender_entry: dict[str, Any],
    mapped_fields: list[dict[str, Any]],
    form_filename: str = "",
    is_fillable_pdf: bool = False,
    source_pdf_path: str | None = None,
) -> dict[str, Any]:
    """Create and persist a new form-filling session."""
    validation = validate_form_fields(mapped_fields)
    session = {
        "id": str(uuid.uuid4()),
        "tender_url": str(tender_entry.get("url", "")).strip(),
        "tender_title": str(tender_entry.get("title", "")).strip() or "Untitled Tender",
        "form_filename": form_filename,
        "is_fillable_pdf": is_fillable_pdf,
        "source_pdf_path": source_pdf_path,
        "fields": mapped_fields,
        "validation": validation,
        "approved_by": None,
        "approved_at": None,
        "created_at": now_ist_iso(),
        "updated_at": now_ist_iso(),
    }
    upsert_form_session(session)
    return session


def update_form_session_fields(
    session_id: str,
    updated_fields: list[dict[str, Any]],
) -> dict[str, Any]:
    """Save edited fields, re-validate, and clear previous approval for re-review."""
    existing = get_form_session_by_id(session_id)
    if existing is None:
        raise ValueError(f"Form session not found: {session_id}")
    session = dict(existing)
    session["fields"] = updated_fields
    session["validation"] = validate_form_fields(updated_fields)
    session["approved_by"] = None
    session["approved_at"] = None
    session["updated_at"] = now_ist_iso()
    upsert_form_session(session)
    return session


def approve_form_session(
    session_id: str,
    approver_name: str,
    allow_with_warnings: bool = True,
) -> dict[str, Any]:
    """Record human approval for a validated form session."""
    approver = str(approver_name or "").strip()
    if not approver:
        raise ValueError("Approver name is required.")

    existing = get_form_session_by_id(session_id)
    if existing is None:
        raise ValueError(f"Form session not found: {session_id}")

    validation = validate_form_fields(existing.get("fields", []))
    if not validation["valid"]:
        raise ValueError(
            f"Cannot approve form with {len(validation['errors'])} validation error(s). Fix them first."
        )
    if not allow_with_warnings and validation["warnings"]:
        raise ValueError("Warnings remain unresolved.")

    session = dict(existing)
    session["validation"] = validation
    session["approved_by"] = approver
    session["approved_at"] = now_ist_iso()
    session["updated_at"] = now_ist_iso()
    upsert_form_session(session)
    return session


def save_user_value_to_company_profile(field_label: str, value: str) -> str | None:
    """Save an explicitly user-approved value into company.json when it maps cleanly."""
    clean_val = str(value or "").strip()
    if not clean_val:
        return None
    low = field_label.lower()
    company = load_json("company.json", {})
    key_map = {
        "pan": "pan",
        "gst": "gstin",
        "gstin": "gstin",
        "cin": "cin",
        "udyam": "udyam",
        "email": "email",
        "e-mail": "email",
        "phone": "phone",
        "mobile": "phone",
        "address": "address",
    }
    target_key = next((v for k, v in key_map.items() if k in low), None)
    if not target_key:
        return None
    company[target_key] = clean_val
    save_json("company.json", company)
    from match import re_evaluate_all_results

    re_evaluate_all_results(company)
    return target_key


def populate_fillable_pdf(source_pdf_bytes: bytes, session: dict[str, Any]) -> bytes:
    """Populate native AcroForm PDF fields into a new copy without modifying the original."""
    doc = pymupdf.open(stream=bytes(source_pdf_bytes), filetype="pdf")
    values_by_pdf_name: dict[str, str] = {}
    for field in session.get("fields", []):
        pdf_name = str(field.get("pdf_field_name") or "").strip()
        val = str(field.get("value") or "").strip()
        if pdf_name and val:
            values_by_pdf_name[pdf_name] = val

    try:
        for page in doc:
            for widget in page.widgets() or []:
                name = str(widget.field_name or "").strip()
                if name in values_by_pdf_name:
                    val = values_by_pdf_name[name]
                    if widget.field_type == pymupdf.PDF_WIDGET_TYPE_CHECKBOX:
                        widget.field_value = val.lower() in ("true", "yes", "1", "checked", "on")
                    else:
                        widget.field_value = val
                    widget.update()
        return doc.tobytes(deflate=True)
    finally:
        doc.close()


def export_entry_sheet_markdown(session: dict[str, Any]) -> str:
    """Export a copy-ready Markdown sheet for manual entry on the official portal."""
    is_approved = bool(session.get("approved_by"))
    banner = (
        f"APPROVED by {session['approved_by']} at {session.get('approved_at', '')}"
        if is_approved
        else "DRAFT — NOT APPROVED (review and approve before portal submission)"
    )
    lines = [
        f"# Application Form Entry Sheet: {session.get('tender_title', 'Untitled Tender')}",
        "",
        f"**Status:** {banner}",
        f"**Tender URL:** {session.get('tender_url', '')}",
        f"**Form File:** {session.get('form_filename', '')}",
        "",
        "> Copy these verified values into the official procurement portal in your browser.",
        "> DSC signing, CAPTCHA, OTP, and final submission must be completed manually.",
        "",
    ]

    sections: dict[str, list[dict[str, Any]]] = {}
    for field in session.get("fields", []):
        sec = str(field.get("section", "Tender-Specific Questions"))
        sections.setdefault(sec, []).append(field)

    for sec in FORM_SECTIONS:
        items = sections.get(sec)
        if not items:
            continue
        lines.append(f"## {sec}")
        lines.append("")
        lines.append("| Field | Required | Value | Status | Confidence | Source |")
        lines.append("|---|---|---|---|---|---|")
        for f in items:
            req = "Yes" if f.get("required") else "No"
            val = str(f.get("value") or "").replace("|", "\\|")
            lines.append(
                f"| {f.get('label', '')} | {req} | {val} | {f.get('status', '')} | {f.get('confidence', '')} | {f.get('source_ref', f.get('source', ''))} |"
            )
            if f.get("calculation"):
                lines.append(f"| _Calculation_ | | {f['calculation']} | | | |")
        lines.append("")

    return "\n".join(lines)


def export_entry_sheet_csv(session: dict[str, Any]) -> str:
    """Export a copy-ready CSV sheet for manual review or portal entry."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["Section", "Field", "Type", "Required", "Value", "Status", "Confidence", "Source", "Calculation", "Approved By"]
    )
    approver = session.get("approved_by") or "DRAFT (NOT APPROVED)"
    for f in session.get("fields", []):
        writer.writerow(
            [
                f.get("section", "Tender-Specific Questions"),
                f.get("label", ""),
                f.get("field_type", "text"),
                "Yes" if f.get("required") else "No",
                f.get("value", ""),
                f.get("status", ""),
                f.get("confidence", ""),
                f.get("source_ref", f.get("source", "")),
                f.get("calculation") or "",
                approver,
            ]
        )
    return buf.getvalue()
