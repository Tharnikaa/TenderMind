"""PDF requirement extraction using PyMuPDF and Gemini with clause verification."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pymupdf

from llm import ask_llm_json

VALID_TYPES = {"turnover", "experience", "certificate", "similar_work", "other"}

EXTRACTION_PROMPT = """You are extracting eligibility and qualification requirements from an Indian government tender document.
Read the pages below (marked with [Page N]) and return a JSON array of requirement objects.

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


def extract_requirements(pdf_source: str | Path | bytes) -> list[dict[str, Any]]:
    """Extract and verify tender requirements from a PDF."""
    pages = read_pdf_pages(pdf_source)
    if not any(p.get("text", "").strip() for p in pages):
        raise ValueError(
            "No selectable text found in this PDF (it may be scanned or blank). OCR is not supported."
        )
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

    return requirements
