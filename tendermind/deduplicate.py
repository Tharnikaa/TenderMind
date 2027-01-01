"""Three-stage tender requirement deduplication: exact, structured, and semantic."""

from __future__ import annotations

import re
from typing import Any

from llm import ask_llm_json
from validate import normalize_for_match

SEMANTIC_COMPARE_PROMPT = """You are comparing two extracted tender eligibility requirements to decide whether they represent the exact same requirement.

Requirement A:
- Category: {cat_a} / {sub_a}
- Condition: {cond_a}
- Value: {val_a} {curr_a} {unit_a} (Period: {per_a})
- Clause: {text_a}

Requirement B:
- Category: {cat_b} / {sub_b}
- Condition: {cond_b}
- Value: {val_b} {curr_b} {unit_b} (Period: {per_b})
- Clause: {text_b}

Classify the relationship as EXACTLY ONE of:
- "SAME_REQUIREMENT": Both clauses state the exact same obligation/criterion (just worded differently or repeated).
- "RELATED_BUT_DIFFERENT": They are in a similar area (e.g. both financial or both experience) or share a monetary amount, but are distinct requirements (e.g. solvency vs similar work, or different thresholds/scopes).
- "UNRELATED": Different requirements.

Return ONLY a JSON object with keys:
- "relation": one of "SAME_REQUIREMENT", "RELATED_BUT_DIFFERENT", "UNRELATED"
- "reason": brief 1-sentence explanation
"""

_CERT_STOP_WORDS = {"certificate", "certification", "number", "no", "card", "copy", "registration", "reg", "details", "valid"}


def _norm_token_str(val: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(val or "").lower()).strip()


def _normalize_cert_name(name: Any) -> str:
    cleaned = _norm_token_str(name)
    tokens = [t for t in cleaned.split() if t not in _CERT_STOP_WORDS]
    return " ".join(tokens) if tokens else cleaned


def _values_conflict(v1: Any, v2: Any) -> bool:
    """Return True when both values are present and meaningfully different."""
    if v1 is None or v2 is None:
        return False
    if isinstance(v1, (int, float)) and isinstance(v2, (int, float)) and not isinstance(v1, bool) and not isinstance(v2, bool):
        return abs(float(v1) - float(v2)) > 1e-6
    return _norm_token_str(v1) != _norm_token_str(v2)


def _periods_conflict(p1: Any, p2: Any) -> bool:
    if not p1 or not p2:
        return False
    return _norm_token_str(p1) != _norm_token_str(p2)


def _operators_conflict(o1: Any, o2: Any) -> bool:
    if not o1 or not o2:
        return False
    return str(o1).strip() != str(o2).strip()


def _stage_a_exact_match(r1: dict[str, Any], r2: dict[str, Any]) -> bool:
    """Stage A: Exact normalized text + category match."""
    cat1 = _norm_token_str(r1.get("category") or r1.get("type") or "")
    cat2 = _norm_token_str(r2.get("category") or r2.get("type") or "")
    t1 = normalize_for_match(r1.get("text", ""))
    t2 = normalize_for_match(r2.get("text", ""))
    if not t1 or not t2:
        return False
    if t1 == t2 and (not cat1 or not cat2 or cat1 == cat2):
        return True
    if len(min(t1, t2, key=len)) >= 30 and (t1 in t2 or t2 in t1) and cat1 == cat2:
        return True
    return False


def _stage_b_structured_match(r1: dict[str, Any], r2: dict[str, Any]) -> str:
    """Stage B: Structured field comparison.

    Returns:
    - "MERGE": same structured criterion without conflicting values
    - "CONFLICT": same criterion/subcategory but conflicting values (do NOT silently merge)
    - "NO_MATCH": distinct or insufficient structured overlap
    """
    cat1 = _norm_token_str(r1.get("category") or r1.get("type") or "")
    cat2 = _norm_token_str(r2.get("category") or r2.get("type") or "")
    if not cat1 or not cat2 or cat1 != cat2:
        return "NO_MATCH"

    sub1 = _norm_token_str(r1.get("subcategory") or "")
    sub2 = _norm_token_str(r2.get("subcategory") or "")
    if sub1 and sub2 and sub1 != sub2:
        # Different subcategories (e.g., solvency vs annual_turnover) must remain separate
        return "NO_MATCH"

    # Legacy type compatibility when subcategory is absent
    legacy_type1 = _norm_token_str(r1.get("type") or "")
    legacy_type2 = _norm_token_str(r2.get("type") or "")
    if legacy_type1 and legacy_type2 and legacy_type1 != legacy_type2:
        return "NO_MATCH"

    # Certificate / registration name matching
    if cat1 in ("registration", "certificate") or sub1 in ("gst", "pan", "government_contractor_registration", "technical_certifications"):
        c1 = _normalize_cert_name(r1.get("value") or r1.get("condition") or "")
        c2 = _normalize_cert_name(r2.get("value") or r2.get("condition") or "")
        if c1 and c2 and (c1 == c2 or (len(min(c1, c2, key=len)) >= 3 and (c1 in c2 or c2 in c1))):
            return "MERGE"
        return "NO_MATCH"

    # Require matching subcategory (or matching legacy turnover/experience type) for structured merge
    has_same_sub = bool(sub1 and sub2 and sub1 == sub2)
    has_same_legacy = bool(legacy_type1 in ("turnover", "experience") and legacy_type1 == legacy_type2)
    if not (has_same_sub or has_same_legacy):
        return "NO_MATCH"

    # If both have values and they differ, flag conflict rather than silently discarding
    if _values_conflict(r1.get("value"), r2.get("value")):
        return "CONFLICT"

    if _operators_conflict(r1.get("operator"), r2.get("operator")):
        return "CONFLICT"

    if _periods_conflict(r1.get("period"), r2.get("period")):
        return "CONFLICT"

    # Same category + subcategory + compatible value/operator/period
    if r1.get("value") is not None and r2.get("value") is not None:
        curr1 = _norm_token_str(r1.get("currency") or "")
        curr2 = _norm_token_str(r2.get("currency") or "")
        if curr1 and curr2 and curr1 != curr2:
            return "NO_MATCH"
        return "MERGE"

    # One has concrete value and one is null (e.g., checklist restatement of same subcategory)
    cond1 = _norm_token_str(r1.get("condition") or "")
    cond2 = _norm_token_str(r2.get("condition") or "")
    if cond1 and cond2 and (cond1 == cond2 or cond1 in cond2 or cond2 in cond1):
        return "MERGE"

    # Check if null-value clause mentions the same subcategory keywords
    sub_words = set(sub1.split()) if sub1 else set()
    t1_words = set(_norm_token_str(r1.get("text", "")).split())
    t2_words = set(_norm_token_str(r2.get("text", "")).split())
    if sub_words and sub_words.issubset(t1_words) and sub_words.issubset(t2_words):
        return "MERGE"

    return "NO_MATCH"


def _stage_c_semantic_match(
    r1: dict[str, Any],
    r2: dict[str, Any],
    *,
    use_semantic_llm: bool = True,
) -> str:
    """Stage C: Semantic comparison via LLM.

    Returns 'SAME_REQUIREMENT', 'RELATED_BUT_DIFFERENT', or 'UNRELATED'.
    """
    cat1 = _norm_token_str(r1.get("category") or r1.get("type") or "")
    cat2 = _norm_token_str(r2.get("category") or r2.get("type") or "")
    if cat1 and cat2 and cat1 != cat2:
        return "UNRELATED"

    sub1 = _norm_token_str(r1.get("subcategory") or "")
    sub2 = _norm_token_str(r2.get("subcategory") or "")
    if sub1 and sub2 and sub1 != sub2:
        return "RELATED_BUT_DIFFERENT"

    if _values_conflict(r1.get("value"), r2.get("value")):
        return "RELATED_BUT_DIFFERENT"

    if not use_semantic_llm:
        return "UNRELATED"

    prompt = SEMANTIC_COMPARE_PROMPT.format(
        cat_a=r1.get("category", r1.get("type", "")),
        sub_a=r1.get("subcategory", ""),
        cond_a=r1.get("condition", ""),
        val_a=r1.get("value"),
        curr_a=r1.get("currency", ""),
        unit_a=r1.get("unit", ""),
        per_a=r1.get("period", ""),
        text_a=r1.get("text", ""),
        cat_b=r2.get("category", r2.get("type", "")),
        sub_b=r2.get("subcategory", ""),
        cond_b=r2.get("condition", ""),
        val_b=r2.get("value"),
        curr_b=r2.get("currency", ""),
        unit_b=r2.get("unit", ""),
        per_b=r2.get("period", ""),
        text_b=r2.get("text", ""),
    )
    try:
        res = ask_llm_json(prompt)
    except Exception:
        return "UNRELATED"

    if isinstance(res, dict):
        rel = str(res.get("relation", "")).strip().upper()
        if rel in ("SAME_REQUIREMENT", "RELATED_BUT_DIFFERENT", "UNRELATED"):
            return rel
    return "UNRELATED"


def _entry_score(req: dict[str, Any]) -> tuple[int, int, int, float]:
    has_val = 1 if req.get("value") is not None else 0
    is_ver = 1 if req.get("verified") else 0
    text_len = len(str(req.get("text", "")))
    conf = float(req.get("confidence") or 0.0)
    return (has_val, is_ver, text_len, conf)


def _merge_source_references(r1: dict[str, Any], r2: dict[str, Any]) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()

    for src in (r1, r2):
        raw_refs = src.get("source_references")
        if isinstance(raw_refs, list) and raw_refs:
            for item in raw_refs:
                if not isinstance(item, dict):
                    continue
                p = int(item.get("page") or src.get("page") or 0)
                t = str(item.get("text") or "").strip()
                key = (p, normalize_for_match(t))
                if t and key not in seen:
                    seen.add(key)
                    refs.append({"page": p, "text": t})
        else:
            p = int(src.get("page") or 0)
            t = str(src.get("text") or "").strip()
            key = (p, normalize_for_match(t))
            if t and key not in seen:
                seen.add(key)
                refs.append({"page": p, "text": t})
    return refs


def _merge_two_requirements(req1: dict[str, Any], req2: dict[str, Any], candidate_idx: int) -> dict[str, Any]:
    """Consolidate two duplicate requirements, preserving all evidence and metadata."""
    primary, secondary = (req1, req2) if _entry_score(req1) >= _entry_score(req2) else (req2, req1)

    pages1 = req1.get("pages") or ([req1["page"]] if req1.get("page") else [])
    pages2 = req2.get("pages") or ([req2["page"]] if req2.get("page") else [])
    all_pages = sorted({int(p) for p in pages1 + pages2 if isinstance(p, (int, float)) and int(p) > 0})

    merged = dict(primary)
    merged["mandatory"] = bool(req1.get("mandatory", True) or req2.get("mandatory", True))

    for field in ("value", "currency", "unit", "period", "operator", "condition", "subcategory"):
        if not merged.get(field) and secondary.get(field) is not None:
            merged[field] = secondary[field]

    # Merge evidence_required lists without duplicates
    ev_list: list[str] = []
    ev_seen: set[str] = set()
    for src in (primary, secondary):
        for ev in src.get("evidence_required") or []:
            ev_str = str(ev).strip()
            ev_key = ev_str.lower()
            if ev_str and ev_key not in ev_seen:
                ev_seen.add(ev_key)
                ev_list.append(ev_str)
    merged["evidence_required"] = ev_list

    # Preserve verification status: verified if either was verified on its source page
    merged["verified"] = bool(req1.get("verified", False) or req2.get("verified", False))
    if merged["verified"]:
        merged["validation_status"] = "verified"
    elif "needs_review" in (req1.get("validation_status"), req2.get("validation_status")):
        merged["validation_status"] = "needs_review"

    merged["confidence"] = max(float(req1.get("confidence") or 0.0), float(req2.get("confidence") or 0.0))
    merged["source_references"] = _merge_source_references(req1, req2)
    if all_pages:
        merged["pages"] = all_pages

    merged_from = list(merged.get("merged_from") or [])
    secondary_label = secondary.get("requirement_id") or f"candidate_{candidate_idx}"
    if secondary_label not in merged_from:
        merged_from.append(secondary_label)
    merged["merged_from"] = merged_from
    return merged


def _mark_conflict(r1: dict[str, Any], r2: dict[str, Any]) -> None:
    """Flag both conflicting requirements for review without silently discarding either."""
    for item, other in ((r1, r2), (r2, r1)):
        item["validation_status"] = "needs_review"
        item["verified"] = False
        notes = list(item.get("validation_notes") or [])
        note = (
            f"Conflicting value/period with clause on page {other.get('page', '?')}: "
            f"{other.get('value')} vs {item.get('value')}."
        )
        if note not in notes:
            notes.append(note)
        item["validation_notes"] = notes
        item["conflict_detected"] = True


def deduplicate_requirements_with_stats(
    requirements: list[dict[str, Any]],
    *,
    use_semantic_llm: bool = True,
) -> dict[str, Any]:
    """Run 3-stage deduplication (Exact -> Structured -> Semantic) and assign stable IDs."""
    consolidated: list[dict[str, Any]] = []
    merged_count = 0

    for cand_idx, req in enumerate(requirements, start=1):
        if not isinstance(req, dict):
            continue
        item = dict(req)
        if not item.get("source_references") and item.get("text"):
            item["source_references"] = [{"page": int(item.get("page") or 0), "text": str(item.get("text", ""))}]
        if "pages" not in item and item.get("page"):
            item["pages"] = [int(item["page"])]

        matched_idx = -1
        for idx, existing in enumerate(consolidated):
            # Stage A: Exact match
            if _stage_a_exact_match(existing, item):
                matched_idx = idx
                break

            # Stage B: Structured match
            struct_res = _stage_b_structured_match(existing, item)
            if struct_res == "MERGE":
                matched_idx = idx
                break
            if struct_res == "CONFLICT":
                _mark_conflict(existing, item)
                continue

            # Stage C: Semantic match
            if _stage_c_semantic_match(existing, item, use_semantic_llm=use_semantic_llm) == "SAME_REQUIREMENT":
                matched_idx = idx
                break

        if matched_idx >= 0:
            consolidated[matched_idx] = _merge_two_requirements(consolidated[matched_idx], item, cand_idx)
            merged_count += 1
        else:
            consolidated.append(item)

    # Assign stable sequential requirement IDs after consolidation
    for idx, req in enumerate(consolidated, start=1):
        req["requirement_id"] = f"REQ-{idx:03d}"

    return {
        "requirements": consolidated,
        "duplicates_merged": merged_count,
    }


def deduplicate_requirements(
    requirements: list[dict[str, Any]],
    *,
    use_semantic_llm: bool = True,
) -> list[dict[str, Any]]:
    """Backward-compatible wrapper returning only the consolidated requirement list."""
    return deduplicate_requirements_with_stats(requirements, use_semantic_llm=use_semantic_llm)["requirements"]
