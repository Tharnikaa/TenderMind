"""Source evidence and structured requirement validation."""

from __future__ import annotations

import re
from typing import Any

VALID_VALIDATION_STATUSES = ("verified", "needs_review", "rejected")

_MIN_OPERATOR_WORDS = ("at least", "minimum", "not less than", ">=", "more than", "above", "exceeding")
_MAX_OPERATOR_WORDS = ("at most", "maximum", "not more than", "not exceeding", "<=", "less than", "below", "within")
_MANDATORY_WORDS = ("must", "shall", "mandatory", "essential", "required", "compulsory", "bound to")
_OPTIONAL_WORDS = ("optional", "desirable", "preferable", "preferably", "may be")


def normalize_for_match(text: str) -> str:
    """Normalize whitespace, case, and line-wrap hyphens for clause verification."""
    cleaned = str(text or "").replace("\u00ad", "")
    cleaned = re.sub(r"-\s*\n\s*", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    return cleaned


def _strip_punctuation(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def _tokenize(text: str) -> list[str]:
    norm = _strip_punctuation(normalize_for_match(text))
    stop = {"the", "a", "an", "of", "and", "or", "in", "to", "for", "with", "be", "is", "are", "by", "as", "on", "at"}
    return [t for t in norm.split() if t and t not in stop]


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
    if relaxed_clause in relaxed_page:
        return True

    # Tertiary check ignoring punctuation differences
    punct_clause = _strip_punctuation(norm_clause)
    punct_page = _strip_punctuation(norm_page)
    return bool(punct_clause and punct_clause in punct_page)


def _token_overlap_score(clause: str, page_text: str) -> float:
    """Compute fraction of meaningful clause tokens present in page_text."""
    c_tokens = _tokenize(clause)
    if not c_tokens:
        return 0.0
    p_tokens = set(_tokenize(page_text))
    if not p_tokens:
        return 0.0
    hits = sum(1 for t in c_tokens if t in p_tokens)
    return hits / len(c_tokens)


def _locate_clause(
    clause: str,
    claimed_page: int,
    page_map: dict[int, str],
    *,
    min_token_overlap: float = 0.65,
) -> tuple[str, int | None, float]:
    """Locate clause in page_map.

    Returns (match_kind, matched_page, overlap_score) where match_kind is:
    - "exact": found via normalized substring match on claimed_page
    - "relocated": found via normalized substring match on another page
    - "paraphrased": high token overlap on claimed_page (or another page)
    - "missing": not found
    """
    if not clause or not page_map:
        return "missing", None, 0.0

    if claimed_page in page_map and verify_clause_on_page(clause, page_map[claimed_page]):
        return "exact", claimed_page, 1.0

    # Check other pages in case the LLM cited the wrong page number
    for p_num, p_text in sorted(page_map.items()):
        if p_num != claimed_page and verify_clause_on_page(clause, p_text):
            return "relocated", p_num, 1.0

    # Check token overlap on claimed page first, then all pages
    best_page: int | None = None
    best_score = 0.0
    if claimed_page in page_map:
        score = _token_overlap_score(clause, page_map[claimed_page])
        best_page = claimed_page
        best_score = score

    for p_num, p_text in sorted(page_map.items()):
        if p_num == claimed_page:
            continue
        score = _token_overlap_score(clause, p_text)
        if score > best_score:
            best_score = score
            best_page = p_num

    if best_score >= min_token_overlap and best_page is not None:
        return "paraphrased", best_page, best_score

    return "missing", None, best_score


def _value_supported_in_text(value: Any, text: str) -> bool:
    """Check whether an extracted numeric/string value has support in source text."""
    if value is None:
        return True
    norm_text = normalize_for_match(text)
    if not norm_text:
        return False

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        num = float(value)
        # Extract all numbers from text (handling Indian/standard comma grouping)
        raw_nums = re.findall(r"\d[\d,]*(?:\.\d+)?", norm_text)
        candidates: list[float] = []
        for raw in raw_nums:
            try:
                candidates.append(float(raw.replace(",", "")))
            except ValueError:
                continue
        if num in candidates:
            return True
        # Check Lakh (1e5) and Crore (1e7) conversions
        for raw_m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*(lakh|lakhs|lac|lacs|crore|crores|cr)\b", norm_text):
            try:
                base = float(raw_m.group(1).replace(",", ""))
                unit = raw_m.group(2)
                mult = 100_000.0 if unit.startswith("l") else 10_000_000.0
                if abs(base * mult - num) <= 1.0:
                    return True
            except ValueError:
                continue
        return False

    # String value: check if key tokens appear in text
    val_tokens = _tokenize(str(value))
    if not val_tokens:
        return True
    text_tokens = set(_tokenize(norm_text))
    return any(t in text_tokens for t in val_tokens)


def _operator_supported(operator: Any, text: str) -> bool:
    if not operator:
        return True
    op = str(operator).strip()
    norm = normalize_for_match(text)
    if op in (">=", ">"):
        if any(w in norm for w in _MAX_OPERATOR_WORDS) and not any(w in norm for w in _MIN_OPERATOR_WORDS):
            return False
    elif op in ("<=", "<"):
        if any(w in norm for w in _MIN_OPERATOR_WORDS) and not any(w in norm for w in _MAX_OPERATOR_WORDS):
            return False
    return True


def _period_supported(period: Any, text: str) -> bool:
    if not period:
        return True
    p_tokens = _tokenize(str(period))
    if not p_tokens:
        return True
    t_tokens = set(_tokenize(text))
    # Require year/number tokens in period to appear in text
    year_tokens = [t for t in p_tokens if re.search(r"\d", t)]
    if year_tokens:
        return all(yt in t_tokens for yt in year_tokens)
    return any(t in t_tokens for t in p_tokens)


def _mandatory_supported(mandatory: Any, text: str) -> bool:
    if mandatory is None:
        return True
    norm = normalize_for_match(text)
    if mandatory is False and any(w in norm for w in _MANDATORY_WORDS) and not any(w in norm for w in _OPTIONAL_WORDS):
        return False
    if mandatory is True and any(w in norm for w in _OPTIONAL_WORDS) and not any(w in norm for w in _MANDATORY_WORDS):
        return False
    return True


def validate_requirement(
    req: dict[str, Any],
    page_map: dict[int, str],
    *,
    min_token_overlap: float = 0.65,
) -> dict[str, Any]:
    """Validate a single extracted requirement against source pages and rules.

    Sets `validation_status` ('verified' | 'needs_review' | 'rejected'),
    `verified` (bool), `confidence` (float), and `validation_notes` (list[str]).
    """
    validated = dict(req)
    notes: list[str] = []
    text = str(validated.get("text", "") or "").strip()

    if not text or len(text) < 5:
        validated["validation_status"] = "rejected"
        validated["verified"] = False
        validated["confidence"] = 0.0
        validated["validation_notes"] = ["Empty or insufficient source clause text."]
        return validated

    try:
        claimed_page = int(validated.get("page") or 0)
    except (TypeError, ValueError):
        claimed_page = 0

    page_exists = claimed_page in page_map
    match_kind, matched_page, overlap = _locate_clause(
        text, claimed_page, page_map, min_token_overlap=min_token_overlap
    )

    if match_kind == "missing":
        validated["validation_status"] = "rejected"
        validated["verified"] = False
        validated["confidence"] = round(overlap, 2)
        if not page_exists:
            notes.append(f"Claimed page {claimed_page} does not exist and clause was not found in document.")
        else:
            notes.append("Quoted clause could not be located in the tender document.")
        validated["validation_notes"] = notes
        return validated

    source_page = matched_page if matched_page is not None else claimed_page
    source_text = page_map.get(source_page, "")
    needs_review = False
    confidence = 0.96

    if match_kind == "relocated":
        needs_review = True
        confidence = 0.80
        notes.append(f"Clause not on claimed page {claimed_page}; located on page {source_page}.")
        validated["page"] = source_page
    elif match_kind == "paraphrased":
        needs_review = True
        confidence = round(max(0.55, min(0.85, overlap)), 2)
        notes.append(f"Clause appears paraphrased (token overlap {confidence:.0%}) on page {source_page}.")
        validated["page"] = source_page

    # Structured field checks against source text (use both clause and page text)
    evidence_text = f"{text}\n{source_text}"
    if not _value_supported_in_text(validated.get("value"), evidence_text):
        needs_review = True
        confidence = min(confidence, 0.70)
        notes.append(f"Extracted value ({validated.get('value')}) not clearly supported by source text.")

    if not _operator_supported(validated.get("operator"), text):
        needs_review = True
        confidence = min(confidence, 0.75)
        notes.append(f"Operator '{validated.get('operator')}' may conflict with clause wording.")

    if not _period_supported(validated.get("period"), evidence_text):
        needs_review = True
        confidence = min(confidence, 0.75)
        notes.append(f"Period '{validated.get('period')}' not clearly supported by source text.")

    if not _mandatory_supported(validated.get("mandatory"), text):
        needs_review = True
        confidence = min(confidence, 0.75)
        notes.append("Mandatory flag may conflict with clause wording.")

    # Ensure source_references is populated
    if not validated.get("source_references"):
        validated["source_references"] = [{"page": source_page, "text": text}]
    if not validated.get("pages"):
        validated["pages"] = [source_page] if source_page > 0 else []

    if needs_review:
        validated["validation_status"] = "needs_review"
        validated["verified"] = False
    else:
        validated["validation_status"] = "verified"
        validated["verified"] = True

    validated["confidence"] = round(confidence, 2)
    validated["validation_notes"] = notes
    return validated


def validate_requirements(
    candidates: list[dict[str, Any]],
    page_map: dict[int, str],
    *,
    min_token_overlap: float = 0.65,
) -> dict[str, Any]:
    """Validate all candidate requirements and separate rejected items."""
    validated: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        res = validate_requirement(candidate, page_map, min_token_overlap=min_token_overlap)
        if res["validation_status"] == "rejected":
            rejected.append(res)
        else:
            validated.append(res)

    return {
        "validated": validated,
        "rejected": rejected,
        "raw_count": len(candidates),
        "validated_count": len(validated),
        "rejected_count": len(rejected),
    }
