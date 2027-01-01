"""PDF reading, section-aware chunking, and LLM candidate extraction pipeline."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

import pymupdf

from deduplicate import deduplicate_requirements, deduplicate_requirements_with_stats
from llm import ask_llm_json
from validate import normalize_for_match, validate_requirements, verify_clause_on_page

VALID_CATEGORIES = {
    "financial",
    "experience",
    "registration",
    "technical",
    "legal",
    "submission",
    "other",
}
VALID_TYPES = {"turnover", "experience", "certificate", "similar_work", "other"}
VALID_OPERATORS = {">=", "<=", "=", ">", "<", "exists", "not_exists"}

_SECTION_HEADING_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+[A-Z][A-Za-z0-9\s,&/\-]{3,}|"
    r"(?:SECTION|CHAPTER|PART|ANNEXURE|APPENDIX|SCHEDULE)\s+[A-Z0-9IVX]+|"
    r"[A-Z][A-Z\s,&/\-]{6,})$"
)

EXTRACTION_PROMPT = """You are extracting eligibility and qualification requirements from an Indian government tender document.
Read the pages below (marked with [Page N]) and return a JSON array of distinct requirement objects.

Rules:
1. Extract ONLY actual eligibility, qualification, statutory, technical, financial, legal, and submission requirements.
2. Ignore general instructions, BOQ item rates/quantities, table of contents, and unrelated tender boilerplate.
3. Preserve the EXACT original clause wording in "text". Do NOT paraphrase or invent words.
4. Do NOT invent or infer missing monetary values, years, periods, or evidence documents; use null or [] when not explicitly stated.
5. Avoid repeating identical clauses already stated on the same pages.

Each object MUST have these exact keys:
- "category": one of "financial", "experience", "registration", "technical", "legal", "submission", "other"
- "subcategory": concise snake_case label (e.g., "annual_turnover", "net_profit", "solvency", "bidding_capacity", "similar_work", "previous_projects", "completion_experience", "gst", "pan", "government_contractor_registration", "qualified_engineers", "technical_personnel", "equipment", "technical_certifications", "blacklisting", "litigation", "statutory_compliance", "emd", "bid_validity", "required_declarations", "submission_conditions", or another accurate snake_case subcategory)
- "condition": short human-readable summary of the requirement
- "text": exact verbatim clause copied from the tender text
- "operator": one of ">=", "<=", "=", ">", "<", "exists", "not_exists", or null
- "value": numeric value (integer INR for money: Lakhs = 100000, Crores = 10000000; integer for years/counts), certificate/document name string, or null if not stated
- "currency": "INR" if monetary, else null
- "unit": "rupees", "years", "percent", "count", etc., or null
- "period": financial year range or duration string if explicitly stated (e.g. "FY 2023-24 to FY 2025-26", "last 5 years"), else null
- "mandatory": boolean (true if mandatory/must/shall, false if optional/desirable, null if unclear)
- "evidence_required": JSON array of supporting documents explicitly requested in the clause (or [])
- "page": integer page number from the [Page N] marker where the clause appears

Return ONLY a JSON array. If a chunk has no eligibility requirements, return [].

Tender pages:
{pages_text}
"""


def _infer_legacy_type(
    category: str,
    subcategory: str,
    condition: str,
    text: str,
    raw_type: Any = None,
) -> str:
    """Map new category/subcategory to legacy 5-type taxonomy for backward compatibility."""
    if raw_type and str(raw_type).strip().lower() in VALID_TYPES:
        return str(raw_type).strip().lower()

    sub = subcategory.lower()
    combined = f"{sub} {condition.lower()} {text.lower()}"

    if category == "financial":
        if "turnover" in combined:
            return "turnover"
        if "solvency" in combined:
            return "certificate"
        return "other"
    if category == "experience":
        if "similar" in combined or "completed" in combined and "work" in combined:
            return "similar_work"
        if "year" in combined or "experience" in sub:
            return "experience"
        return "similar_work"
    if category == "registration":
        return "certificate"
    if category == "technical":
        if "iso" in combined or "certif" in combined:
            return "certificate"
        return "other"
    if category == "legal":
        if any(k in combined for k in ("epf", "epfo", "esi", "esic", "pan", "gst", "26as")):
            return "certificate"
        return "other"
    return "other"


def _has_section_heading(page_text: str) -> bool:
    for line in page_text.splitlines()[:8]:
        stripped = line.strip()
        if stripped and _SECTION_HEADING_RE.match(stripped):
            return True
    return False


def read_pdf_pages(pdf_source: str | Path | bytes) -> list[dict[str, Any]]:
    """Extract selectable text page-by-page from a PDF path or bytes."""
    if isinstance(pdf_source, (bytes, bytearray)):
        doc = pymupdf.open(stream=bytes(pdf_source), filetype="pdf")
    else:
        doc = pymupdf.open(str(pdf_source))

    pages: list[dict[str, Any]] = []
    try:
        for index, page in enumerate(doc):
            pages.append({"page": index + 1, "text": page.get_text("text")})
    finally:
        doc.close()
    return pages


def chunk_pages(
    pages: list[dict[str, Any]],
    max_chars: int = 18000,
    max_pages: int = 8,
    overlap_pages: int = 1,
    section_aware: bool = True,
) -> list[list[dict[str, Any]]]:
    """Group PDF pages into bounded, section-aware chunks with small boundary overlap."""
    if not pages:
        return []

    chunks: list[list[dict[str, Any]]] = []
    i = 0
    n = len(pages)

    while i < n:
        current_chunk: list[dict[str, Any]] = []
        current_chars = 0

        while i < n:
            page = pages[i]
            page_len = len(page.get("text", ""))

            if current_chunk:
                exceeds_limits = len(current_chunk) >= max_pages or (current_chars + page_len > max_chars)
                # Prefer breaking cleanly right before a new section heading when chunk is >= 65% full
                soft_section_break = (
                    section_aware
                    and (current_chars >= int(max_chars * 0.65) or len(current_chunk) >= max(2, max_pages - 1))
                    and _has_section_heading(page.get("text", ""))
                )
                if exceeds_limits or soft_section_break:
                    break

            current_chunk.append(page)
            current_chars += page_len
            i += 1

        chunks.append(current_chunk)
        if i >= n:
            break

        # Step back by overlap_pages (capped so we always advance at least 1 page)
        step_back = min(max(0, overlap_pages), max(0, len(current_chunk) - 1))
        i -= step_back

    return chunks


def _normalize_candidate(raw: dict[str, Any]) -> dict[str, Any]:
    category = str(raw.get("category", "") or "").strip().lower()
    if category not in VALID_CATEGORIES:
        # Map legacy type if LLM returned old schema
        raw_t = str(raw.get("type", "other") or "other").strip().lower()
        legacy_to_cat = {
            "turnover": "financial",
            "experience": "experience",
            "similar_work": "experience",
            "certificate": "registration",
            "other": "other",
        }
        category = legacy_to_cat.get(raw_t, "other")

    subcategory = str(raw.get("subcategory") or "").strip().lower().replace(" ", "_")
    condition = str(raw.get("condition") or "").strip()
    text = str(raw.get("text") or "").strip()

    operator = raw.get("operator")
    if operator is not None:
        op_str = str(operator).strip()
        operator = op_str if op_str in VALID_OPERATORS else None

    try:
        page_num = int(raw.get("page", 0))
    except (TypeError, ValueError):
        page_num = 0

    mandatory_raw = raw.get("mandatory")
    mandatory = bool(mandatory_raw) if mandatory_raw is not None else True

    value = raw.get("value")
    legacy_type = _infer_legacy_type(category, subcategory, condition, text, raw.get("type"))

    if legacy_type in ("turnover", "experience") and value is not None:
        try:
            value = int(float(value))
        except (TypeError, ValueError):
            value = None

    currency = raw.get("currency")
    if currency is not None:
        currency = str(currency).strip().upper() or None

    unit = raw.get("unit")
    if unit is not None:
        unit = str(unit).strip().lower() or None

    period = raw.get("period")
    if period is not None:
        period = str(period).strip() or None

    ev_raw = raw.get("evidence_required")
    evidence_required = [str(e).strip() for e in ev_raw if str(e).strip()] if isinstance(ev_raw, list) else []

    return {
        "category": category,
        "subcategory": subcategory or legacy_type,
        "condition": condition or text[:100],
        "type": legacy_type,
        "text": text,
        "operator": operator,
        "value": value,
        "currency": currency,
        "unit": unit,
        "period": period,
        "mandatory": mandatory,
        "evidence_required": evidence_required,
        "page": page_num,
        "source_references": [{"page": page_num, "text": text}] if text else [],
    }


def extract_requirements_from_pages_with_stats(
    pages: list[dict[str, Any]],
    *,
    max_chars: int = 18000,
    max_pages: int = 8,
    overlap_pages: int = 1,
    use_semantic_llm: bool = True,
) -> dict[str, Any]:
    """Extract, validate, and deduplicate tender requirements with full pipeline stats."""
    page_map = {p["page"]: p["text"] for p in pages}
    chunks = chunk_pages(
        pages,
        max_chars=max_chars,
        max_pages=max_pages,
        overlap_pages=overlap_pages,
    )

    raw_candidates: list[dict[str, Any]] = []
    for chunk in chunks:
        formatted_pages = "\n\n".join(
            f"[Page {p['page']}]\n{p['text']}" for p in chunk if p.get("text", "").strip()
        )
        if not formatted_pages.strip():
            continue

        prompt = EXTRACTION_PROMPT.format(pages_text=formatted_pages)
        try:
            parsed = ask_llm_json(prompt)
        except Exception:
            parsed = []

        if not isinstance(parsed, list):
            continue

        for item in parsed:
            if isinstance(item, dict) and str(item.get("text", "")).strip():
                raw_candidates.append(_normalize_candidate(item))

    validation_result = validate_requirements(raw_candidates, page_map)
    dedup_result = deduplicate_requirements_with_stats(
        validation_result["validated"],
        use_semantic_llm=use_semantic_llm,
    )
    consolidated = dedup_result["requirements"]
    needs_review_items = [r for r in consolidated if r.get("validation_status") == "needs_review"]

    stats = {
        "raw_candidates": validation_result["raw_count"],
        "validated_candidates": validation_result["validated_count"],
        "duplicates_merged": dedup_result["duplicates_merged"],
        "rejected_candidates": validation_result["rejected_count"],
        "needs_review": len(needs_review_items),
        "total_unique_requirements": len(consolidated),
    }

    return {
        "requirements": consolidated,
        "needs_review": needs_review_items,
        "rejected": validation_result["rejected"],
        "stats": stats,
    }


def extract_requirements_from_pages(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract, validate, and deduplicate tender requirements from page dicts."""
    return extract_requirements_from_pages_with_stats(pages)["requirements"]


def extract_requirements_from_text_with_stats(
    text: str,
    page_size: int = 15000,
    *,
    use_semantic_llm: bool = True,
) -> dict[str, Any]:
    """Extract, validate, and deduplicate requirements from plain/HTML-stripped text."""
    cleaned = str(text or "").strip()
    if not cleaned:
        raise ValueError("No readable text found on the tender page.")

    pages: list[dict[str, Any]] = []
    for idx in range(0, len(cleaned), page_size):
        pages.append({"page": len(pages) + 1, "text": cleaned[idx : idx + page_size]})
    return extract_requirements_from_pages_with_stats(pages, use_semantic_llm=use_semantic_llm)


def extract_requirements_from_text(text: str, page_size: int = 15000) -> list[dict[str, Any]]:
    """Extract and verify tender requirements from plain/HTML-stripped text."""
    return extract_requirements_from_text_with_stats(text, page_size=page_size)["requirements"]


_DEADLINE_LINE_RE = re.compile(
    r"(?:last\s+date(?:\s+and\s+time)?\s+(?:of|for)\s+(?:closing|online\s+submission|submission)|"
    r"closing\s+(?:date|of\s+online\s+submission)|due\s+date|submission\s+deadline|"
    r"bid\s+submission\s+end|closes?\s+on)\b[^\n]{0,120}",
    re.IGNORECASE,
)
_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_ISO_DATE_RE = re.compile(r"(?<!\d)(20\d{2})[-/.](0?[1-9]|1[0-2])[-/.](0?[1-9]|[12]\d|3[01])(?!\d)")
_DMY_DATE_RE = re.compile(r"(?<!\d)(0?[1-9]|[12]\d|3[01])[-/.](0?[1-9]|1[0-2])[-/.](20\d{2})(?!\d)")
_DMY_TEXT_RE = re.compile(
    r"(?<!\d)(0?[1-9]|[12]\d|3[01])\s+(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)[,\s]+(20\d{2})(?!\d)",
    re.IGNORECASE,
)


def extract_tender_deadline(text: str) -> str | None:
    """Extract the tender submission/closing deadline as YYYY-MM-DD, or None."""
    raw = str(text or "")
    if not raw.strip():
        return None
    flat = re.sub(r"\s+", " ", raw)
    candidates: list[date] = []
    for match in _DEADLINE_LINE_RE.finditer(flat):
        window = flat[match.start() : match.end() + 80]
        for m in _ISO_DATE_RE.finditer(window):
            try:
                candidates.append(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
            except ValueError:
                pass
        for m in _DMY_DATE_RE.finditer(window):
            try:
                candidates.append(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
            except ValueError:
                pass
        for m in _DMY_TEXT_RE.finditer(window):
            mon = _MONTH_MAP.get(m.group(2).lower(), 0)
            if mon:
                try:
                    candidates.append(date(int(m.group(3)), mon, int(m.group(1))))
                except ValueError:
                    pass
    return max(candidates).isoformat() if candidates else None


def extract_deadline_from_pdf(pdf_source: str | Path | bytes) -> str | None:
    """Extract the tender submission deadline from the first 5 pages of a PDF."""
    pages = read_pdf_pages(pdf_source)
    sample = "\n".join(p.get("text", "") for p in pages[:5])
    return extract_tender_deadline(sample)


def extract_requirements_with_stats(
    pdf_source: str | Path | bytes,
    *,
    use_semantic_llm: bool = True,
) -> dict[str, Any]:
    """Extract, validate, and deduplicate requirements from a PDF with pipeline statistics."""
    pages = read_pdf_pages(pdf_source)
    if not any(p.get("text", "").strip() for p in pages):
        raise ValueError(
            "No selectable text found in this PDF (it may be scanned or blank). OCR is not supported."
        )
    return extract_requirements_from_pages_with_stats(pages, use_semantic_llm=use_semantic_llm)


def extract_requirements(pdf_source: str | Path | bytes) -> list[dict[str, Any]]:
    """Extract and verify tender requirements from a PDF."""
    return extract_requirements_with_stats(pdf_source)["requirements"]
