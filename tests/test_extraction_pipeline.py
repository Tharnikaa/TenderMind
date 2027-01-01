"""Tests for the improved hybrid extraction, validation, and deduplication pipeline."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
TENDERMIND_DIR = ROOT / "tendermind"
if str(TENDERMIND_DIR) not in sys.path:
    sys.path.insert(0, str(TENDERMIND_DIR))

import deduplicate
import extract
import validate


def _make_pdf(page_texts: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in page_texts:
        page = doc.new_page()
        page.insert_text((50, 60), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_1_same_turnover_repeated_with_different_wording() -> None:
    pages = [
        {"page": 1, "text": "Average annual financial turnover during the last 3 years shall be at least Rs. 10.75 Lakhs."},
        {"page": 2, "text": "Minimum average annual turnover of Rs. 10,75,000 for FY 2023-24 to FY 2025-26 is required."},
    ]
    mock_candidates = [
        [
            {
                "category": "financial",
                "subcategory": "annual_turnover",
                "condition": "Average annual turnover",
                "text": "Average annual financial turnover during the last 3 years shall be at least Rs. 10.75 Lakhs.",
                "operator": ">=",
                "value": 1075000,
                "currency": "INR",
                "unit": "rupees",
                "period": None,
                "mandatory": True,
                "evidence_required": ["CA turnover certificate"],
                "page": 1,
            },
            {
                "category": "financial",
                "subcategory": "annual_turnover",
                "condition": "Minimum average annual turnover",
                "text": "Minimum average annual turnover of Rs. 10,75,000 for FY 2023-24 to FY 2025-26 is required.",
                "operator": ">=",
                "value": 1075000,
                "currency": "INR",
                "unit": "rupees",
                "period": "FY 2023-24 to FY 2025-26",
                "mandatory": True,
                "evidence_required": ["Audited financial statements"],
                "page": 2,
            },
        ]
    ]
    with patch.object(extract, "ask_llm_json", side_effect=mock_candidates):
        res = extract.extract_requirements_from_pages_with_stats(pages, use_semantic_llm=False)

    assert res["stats"]["raw_candidates"] == 2
    assert res["stats"]["duplicates_merged"] == 1
    assert res["stats"]["total_unique_requirements"] == 1
    req = res["requirements"][0]
    assert req["requirement_id"] == "REQ-001"
    assert req["pages"] == [1, 2]
    assert len(req["source_references"]) == 2
    assert set(req["evidence_required"]) == {"CA turnover certificate", "Audited financial statements"}


def test_2_same_monetary_value_in_two_unrelated_criteria() -> None:
    pages = [
        {
            "page": 1,
            "text": (
                "1. Bank Solvency Certificate must be worth Rs. 7,52,800.\n"
                "2. Similar completed work must be worth Rs. 7,52,800."
            ),
        }
    ]
    mock_candidates = [
        [
            {
                "category": "financial",
                "subcategory": "solvency",
                "condition": "Bank Solvency Certificate",
                "text": "Bank Solvency Certificate must be worth Rs. 7,52,800.",
                "operator": ">=",
                "value": 752800,
                "currency": "INR",
                "unit": "rupees",
                "mandatory": True,
                "evidence_required": ["Bank Solvency Certificate"],
                "page": 1,
            },
            {
                "category": "experience",
                "subcategory": "similar_work",
                "condition": "Similar completed work",
                "text": "Similar completed work must be worth Rs. 7,52,800.",
                "operator": ">=",
                "value": 752800,
                "currency": "INR",
                "unit": "rupees",
                "mandatory": True,
                "evidence_required": ["Completion Certificate"],
                "page": 1,
            },
        ]
    ]
    with patch.object(extract, "ask_llm_json", side_effect=mock_candidates):
        res = extract.extract_requirements_from_pages_with_stats(pages, use_semantic_llm=False)

    assert res["stats"]["duplicates_merged"] == 0
    assert res["stats"]["total_unique_requirements"] == 2
    assert [r["requirement_id"] for r in res["requirements"]] == ["REQ-001", "REQ-002"]


def test_3_same_requirement_on_two_different_pages() -> None:
    clause = "The bidder must hold a valid GST Registration Certificate."
    pdf_bytes = _make_pdf([f"Page 1: {clause}", f"Page 2: {clause}"])
    mock_candidates = [
        [
            {
                "category": "registration",
                "subcategory": "gst",
                "condition": "Valid GST Registration",
                "text": clause,
                "operator": "exists",
                "value": "GST Registration",
                "mandatory": True,
                "evidence_required": ["GST Certificate"],
                "page": 1,
            },
            {
                "category": "registration",
                "subcategory": "gst",
                "condition": "Valid GST Registration",
                "text": clause,
                "operator": "exists",
                "value": "GST Registration",
                "mandatory": True,
                "evidence_required": ["GST Certificate"],
                "page": 2,
            },
        ]
    ]
    with patch.object(extract, "ask_llm_json", side_effect=mock_candidates):
        res = extract.extract_requirements_with_stats(pdf_bytes, use_semantic_llm=False)

    assert res["stats"]["total_unique_requirements"] == 1
    assert res["stats"]["duplicates_merged"] == 1
    assert res["requirements"][0]["pages"] == [1, 2]
    assert len(res["requirements"][0]["source_references"]) == 2


def test_4_requirement_split_between_two_pdf_chunks() -> None:
    pages = [
        {"page": 1, "text": "General instructions page 1."},
        {"page": 2, "text": "The bidder must have at least 5 years of civil construction experience."},
        {"page": 3, "text": "Additional technical terms on page 3."},
    ]
    chunks = extract.chunk_pages(pages, max_chars=500, max_pages=2, overlap_pages=1, section_aware=False)
    # Chunk 1 has pages [1, 2]; Chunk 2 overlaps page 2 -> [2, 3]
    assert len(chunks) == 2
    assert [p["page"] for p in chunks[0]] == [1, 2]
    assert [p["page"] for p in chunks[1]] == [2, 3]

    chunk_responses = [
        [
            {
                "category": "experience",
                "subcategory": "completion_experience",
                "condition": "Minimum 5 years experience",
                "text": "The bidder must have at least 5 years of civil construction experience.",
                "operator": ">=",
                "value": 5,
                "unit": "years",
                "mandatory": True,
                "page": 2,
            }
        ],
        [
            {
                "category": "experience",
                "subcategory": "completion_experience",
                "condition": "Minimum 5 years experience",
                "text": "The bidder must have at least 5 years of civil construction experience.",
                "operator": ">=",
                "value": 5,
                "unit": "years",
                "mandatory": True,
                "page": 2,
            }
        ],
    ]
    with patch.object(extract, "ask_llm_json", side_effect=chunk_responses):
        res = extract.extract_requirements_from_pages_with_stats(
            pages, max_chars=500, max_pages=2, overlap_pages=1, use_semantic_llm=False
        )

    assert res["stats"]["raw_candidates"] == 2
    assert res["stats"]["duplicates_merged"] == 1
    assert res["stats"]["total_unique_requirements"] == 1


def test_5_missing_monetary_value() -> None:
    pages = [{"page": 1, "text": "The bidder must submit a Bank Solvency Certificate from a scheduled bank."}]
    mock_candidates = [
        [
            {
                "category": "financial",
                "subcategory": "solvency",
                "condition": "Bank Solvency Certificate",
                "text": "The bidder must submit a Bank Solvency Certificate from a scheduled bank.",
                "operator": "exists",
                "value": None,
                "currency": None,
                "unit": None,
                "mandatory": True,
                "evidence_required": ["Bank Solvency Certificate"],
                "page": 1,
            }
        ]
    ]
    with patch.object(extract, "ask_llm_json", side_effect=mock_candidates):
        res = extract.extract_requirements_from_pages_with_stats(pages, use_semantic_llm=False)

    assert res["stats"]["total_unique_requirements"] == 1
    req = res["requirements"][0]
    assert req["value"] is None
    assert req["validation_status"] == "verified"
    assert req["verified"] is True


def test_6_incorrect_page_reference() -> None:
    page_map = {
        1: "Cover page of the tender.",
        2: "The bidder must hold valid ISO 9001:2015 certification.",
    }
    candidate = {
        "category": "technical",
        "subcategory": "technical_certifications",
        "condition": "ISO 9001:2015 certification",
        "text": "The bidder must hold valid ISO 9001:2015 certification.",
        "value": "ISO 9001:2015",
        "mandatory": True,
        "page": 99,  # wrong page
    }
    res = validate.validate_requirement(candidate, page_map)
    assert res["validation_status"] == "needs_review"
    assert res["verified"] is False
    assert res["page"] == 2
    assert any("page 99" in n.lower() for n in res["validation_notes"])


def test_7_paraphrased_clause_fails_exact_match_but_marked_needs_review() -> None:
    page_map = {
        1: "Bidders must have completed at least five years of civil engineering and structural steel fabrication works.",
    }
    candidate = {
        "category": "experience",
        "subcategory": "completion_experience",
        "condition": "5 years civil engineering experience",
        "text": "Bidders should possess 5 years experience in civil engineering structural steel fabrication works.",
        "operator": ">=",
        "value": 5,
        "unit": "years",
        "mandatory": True,
        "page": 1,
    }
    assert validate.verify_clause_on_page(candidate["text"], page_map[1]) is False
    res = validate.validate_requirement(candidate, page_map, min_token_overlap=0.55)
    assert res["validation_status"] == "needs_review"
    assert res["verified"] is False


def test_8_two_similar_but_different_requirements_via_semantic_stage() -> None:
    reqs = [
        {
            "category": "experience",
            "subcategory": "similar_work",
            "condition": "Two similar works of Rs 10.75 Lakhs",
            "text": "Completed two similar polycarbonate roofing works each costing not less than Rs. 10.75 Lakhs.",
            "value": None,
            "page": 2,
            "verified": True,
        },
        {
            "category": "experience",
            "subcategory": "similar_work",
            "condition": "Maintenance experience in hospital campus",
            "text": "Bidder must have executed at least one project in an active hospital or institutional campus.",
            "value": None,
            "page": 3,
            "verified": True,
        },
    ]
    with patch.object(
        deduplicate,
        "ask_llm_json",
        return_value={"relation": "RELATED_BUT_DIFFERENT", "reason": "One is value-based, one is site-type-based."},
    ):
        out = deduplicate.deduplicate_requirements_with_stats(reqs, use_semantic_llm=True)

    assert out["duplicates_merged"] == 0
    assert len(out["requirements"]) == 2


def test_9_malformed_llm_json_handled_gracefully() -> None:
    pages = [{"page": 1, "text": "Some tender text on page 1."}]
    with patch.object(extract, "ask_llm_json", return_value="not-a-list-malformed"):
        res = extract.extract_requirements_from_pages_with_stats(pages, use_semantic_llm=False)

    assert res["requirements"] == []
    assert res["stats"]["raw_candidates"] == 0
    assert res["stats"]["total_unique_requirements"] == 0

    with patch.object(extract, "ask_llm_json", side_effect=RuntimeError("API timeout")):
        res_err = extract.extract_requirements_from_pages_with_stats(pages, use_semantic_llm=False)
    assert res_err["requirements"] == []
    assert res_err["stats"]["total_unique_requirements"] == 0


def test_10_conflicting_values_across_tender_clauses_not_silently_discarded() -> None:
    pages = [
        {"page": 1, "text": "Minimum average annual turnover of Rs. 10,00,000 is required."},
        {"page": 4, "text": "Minimum average annual turnover of Rs. 15,00,000 is required."},
    ]
    mock_candidates = [
        [
            {
                "category": "financial",
                "subcategory": "annual_turnover",
                "condition": "Average annual turnover",
                "text": "Minimum average annual turnover of Rs. 10,00,000 is required.",
                "operator": ">=",
                "value": 1000000,
                "currency": "INR",
                "unit": "rupees",
                "mandatory": True,
                "page": 1,
            },
            {
                "category": "financial",
                "subcategory": "annual_turnover",
                "condition": "Average annual turnover",
                "text": "Minimum average annual turnover of Rs. 15,00,000 is required.",
                "operator": ">=",
                "value": 1500000,
                "currency": "INR",
                "unit": "rupees",
                "mandatory": True,
                "page": 4,
            },
        ]
    ]
    with patch.object(extract, "ask_llm_json", side_effect=mock_candidates):
        res = extract.extract_requirements_from_pages_with_stats(pages, use_semantic_llm=False)

    assert res["stats"]["duplicates_merged"] == 0
    assert res["stats"]["total_unique_requirements"] == 2
    assert res["stats"]["needs_review"] == 2
    assert all(r["conflict_detected"] is True for r in res["requirements"])
    assert all(r["validation_status"] == "needs_review" for r in res["requirements"])
