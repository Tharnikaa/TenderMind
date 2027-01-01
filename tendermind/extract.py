"""PDF requirement extraction using PyMuPDF and Gemini with clause verification."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

import pymupdf

from llm import ask_llm_json

VALID_TYPES = {"turnover", "experience", "certificate", "similar_work", "other"}

EXTRACTION_PROMPT = """You are extracting eligibility and qualification requirements from an Indian government tender document.
Read the pages below (marked with [Page N]) and return a JSON array of requirement objects.

Extract only unique criteria from these pages; do not repeat identical or checklist criteria that restate an eligibility clause already present on these pages.
Always extract concrete "value" fields whenever stated or implied (turnover amount in INR, experience in years, canonical certificate name).

Each object MUST have these exact keys:
- "type": one of "turnover", "experience", "certificate", "similar_work", "other"
- "text": the exact verbatim clause copied from the tender text
- "page": integer page number from the [Page N] marker where the clause appears
- "mandatory": boolean (true if required/essential/mandatory, false if optional/desirable)
- "value":
  - for "turnover": integer amount in INR (convert Lakhs = 100000, Crores = 10000000; null if unclear)
  - for "experience": integer number of years (null if unclear)
  - for "certificate": certificate name string (e.g. "ISO 9001"; null if unclear)
  - for "similar_work" or "other": null

Return ONLY a JSON array. If a chunk has no eligibility requirements, return [].

Tender pages:
{pages_text}
"""


def _normalize_cert_name(name: Any) -> str:
    """Normalize certificate name by stripping punctuation and noise words."""
    cleaned = re.sub(r"[^a-z0-9]+", " ", str(name).lower()).strip()
    stop_words = {"certificate", "certification", "number", "no", "card", "copy", "registration", "reg", "details"}
    tokens = [t for t in cleaned.split() if t not in stop_words]
    return " ".join(tokens) if tokens else cleaned


def _are_duplicates(r1: dict[str, Any], r2: dict[str, Any]) -> bool:
    """Determine whether two requirement records represent the same criterion."""
    if r1.get("type") != r2.get("type"):
        return False

    req_type = r1.get("type", "other")
    norm1 = normalize_for_match(r1.get("text", ""))
    norm2 = normalize_for_match(r2.get("text", ""))

    # Exact or near-exact clause text match
    if norm1 and norm2 and norm1 == norm2:
        return True
    if norm1 and norm2 and len(min(norm1, norm2)) >= 25 and (norm1 in norm2 or norm2 in norm1):
        return True

    # Turnover & Experience: compare concrete values and drop null checklist repeats
    if req_type in ("turnover", "experience"):
        v1 = r1.get("value")
        v2 = r2.get("value")
        if v1 is not None and v2 is not None:
            return v1 == v2
        # One is concrete and one is null checklist duplicate
        return True

    # Certificate: compare normalized certificate name or detect checklist reference
    if req_type == "certificate":
        v1 = r1.get("value")
        v2 = r2.get("value")
        if v1 is not None and v2 is not None:
            c1 = _normalize_cert_name(v1)
            c2 = _normalize_cert_name(v2)
            if c1 and c2 and (c1 == c2 or c1 in c2 or c2 in c1):
                return True
            return False
        # One has concrete certificate name and the other is null; verify reference in text
        concrete_val = v1 if v1 is not None else v2
        null_text = norm2 if v1 is not None else norm1
        c_norm = _normalize_cert_name(concrete_val)
        return bool(c_norm and c_norm in null_text)

    # Similar work / other: topic overlap check (e.g. blacklisting, local branch)
    topics = [r"\b(black-?list|debar)", r"\bchennai\b", r"\b(earnest money|emd)\b", r"\bsimilar work"]
    for pat in topics:
        if re.search(pat, norm1) and re.search(pat, norm2):
            return True

    return False


def _entry_score(req: dict[str, Any]) -> tuple[int, int, int]:
    """Score quality to prioritize verified items with concrete values."""
    has_val = 1 if req.get("value") is not None else 0
    is_ver = 1 if req.get("verified") else 0
    text_len = len(req.get("text", ""))
    return (has_val, is_ver, text_len)


def _merge_two_requirements(req1: dict[str, Any], req2: dict[str, Any]) -> dict[str, Any]:
    """Merge duplicate requirements preserving the highest-quality clause and traceability."""
    score1 = _entry_score(req1)
    score2 = _entry_score(req2)
    primary, secondary = (req1, req2) if score1 >= score2 else (req2, req1)

    pages1 = req1.get("pages") or ([req1["page"]] if req1.get("page") else [])
    pages2 = req2.get("pages") or ([req2["page"]] if req2.get("page") else [])
    all_pages = sorted(list({p for p in pages1 + pages2 if isinstance(p, int) and p > 0}))

    merged = dict(primary)
    merged["mandatory"] = bool(req1.get("mandatory", True) or req2.get("mandatory", True))
    if merged.get("value") is None and secondary.get("value") is not None:
        merged["value"] = secondary["value"]
    merged["verified"] = bool(req1.get("verified", False) or req2.get("verified", False))
    if all_pages:
        merged["pages"] = all_pages
    return merged


def deduplicate_requirements(requirements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate exact and semantic near-duplicate requirements across pages and chunks."""
    deduped: list[dict[str, Any]] = []
    for req in requirements:
        matched_idx = -1
        for idx, existing in enumerate(deduped):
            if _are_duplicates(existing, req):
                matched_idx = idx
                break
        if matched_idx >= 0:
            deduped[matched_idx] = _merge_two_requirements(deduped[matched_idx], req)
        else:
            item = dict(req)
            if "pages" not in item and item.get("page"):
                item["pages"] = [item["page"]]
            deduped.append(item)
    return deduped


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


def normalize_for_match(text: str) -> str:
    """Normalize whitespace, case, and line-wrap hyphens for clause verification."""
    cleaned = text.replace("\u00ad", "")
    cleaned = re.sub(r"-\s*\n\s*", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    return cleaned


def verify_clause_on_page(clause: str, page_text: str) -> bool:
    """Return True if the quoted clause appears on the given page text."""
    if not clause or not page_text:
        return False

    norm_clause = normalize_for_match(clause)
    norm_page = normalize_for_match(page_text)
    if not norm_clause:
        return False
    if norm_clause in norm_page:
        return True

    # Secondary check normalizing hyphens/dashes to spaces
    relaxed_clause = re.sub(r"\s+", " ", re.sub(r"[-–—]", " ", norm_clause)).strip()
    relaxed_page = re.sub(r"\s+", " ", re.sub(r"[-–—]", " ", norm_page)).strip()
    return relaxed_clause in relaxed_page


def chunk_pages(
    pages: list[dict[str, Any]],
    max_chars: int = 18000,
    max_pages: int = 8,
) -> list[list[dict[str, Any]]]:
    """Group PDF pages into bounded chunks for batched LLM calls."""
    chunks: list[list[dict[str, Any]]] = []
    current_chunk: list[dict[str, Any]] = []
    current_chars = 0

    for page in pages:
        page_len = len(page.get("text", ""))
        if current_chunk and (
            len(current_chunk) >= max_pages or current_chars + page_len > max_chars
        ):
            chunks.append(current_chunk)
            current_chunk = []
            current_chars = 0
        current_chunk.append(page)
        current_chars += page_len

    if current_chunk:
        chunks.append(current_chunk)
    return chunks


def _normalize_requirement(raw: dict[str, Any], page_map: dict[int, str]) -> dict[str, Any]:
    req_type = str(raw.get("type", "other")).strip().lower()
    if req_type not in VALID_TYPES:
        req_type = "other"

    try:
        page_num = int(raw.get("page", 0))
    except (TypeError, ValueError):
        page_num = 0

    text = str(raw.get("text", "")).strip()
    mandatory = bool(raw.get("mandatory", True))
    value = raw.get("value")

    if req_type in ("turnover", "experience") and value is not None:
        try:
            value = int(float(value))
        except (TypeError, ValueError):
            value = None

    page_text = page_map.get(page_num, "")
    verified = verify_clause_on_page(text, page_text)

    return {
        "type": req_type,
        "text": text,
        "page": page_num,
        "mandatory": mandatory,
        "value": value,
        "verified": verified,
    }


def extract_requirements_from_pages(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract, verify, and deduplicate tender requirements from page dicts."""
    page_map = {p["page"]: p["text"] for p in pages}
    chunks = chunk_pages(pages)

    requirements: list[dict[str, Any]] = []
    for chunk in chunks:
        formatted_pages = "\n\n".join(
            f"[Page {p['page']}]\n{p['text']}" for p in chunk if p["text"].strip()
        )
        if not formatted_pages.strip():
            continue

        prompt = EXTRACTION_PROMPT.format(pages_text=formatted_pages)
        parsed = ask_llm_json(prompt)
        if not isinstance(parsed, list):
            continue

        for item in parsed:
            if isinstance(item, dict) and item.get("text"):
                requirements.append(_normalize_requirement(item, page_map))

    return deduplicate_requirements(requirements)


def extract_requirements_from_text(text: str, page_size: int = 15000) -> list[dict[str, Any]]:
    """Extract and verify tender requirements from plain/HTML-stripped text."""
    cleaned = str(text or "").strip()
    if not cleaned:
        raise ValueError("No readable text found on the tender page.")

    pages: list[dict[str, Any]] = []
    for idx in range(0, len(cleaned), page_size):
        pages.append({"page": len(pages) + 1, "text": cleaned[idx : idx + page_size]})
    return extract_requirements_from_pages(pages)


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


def extract_requirements(pdf_source: str | Path | bytes) -> list[dict[str, Any]]:
    """Extract and verify tender requirements from a PDF."""
    pages = read_pdf_pages(pdf_source)
    if not any(p.get("text", "").strip() for p in pages):
        raise ValueError(
            "No selectable text found in this PDF (it may be scanned or blank). OCR is not supported."
        )
    return extract_requirements_from_pages(pages)
