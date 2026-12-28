"""Unit tests for TenderMind prototype modules."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pymupdf
import pytest
import requests

# Allow importing tendermind modules directly
TENDERMIND_DIR = Path(__file__).resolve().parent.parent / "tendermind"
if str(TENDERMIND_DIR) not in sys.path:
    sys.path.insert(0, str(TENDERMIND_DIR))

import discover
import extract
import match
import storage
import worker


@pytest.fixture()
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect storage.DATA_DIR to a temporary directory for each test."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(storage, "DATA_DIR", data_dir)
    return data_dir


def test_score_6_of_6_listed_100() -> None:
    report = [{"status": "Satisfied", "mandatory": True} for _ in range(6)]
    summary = match.score_report(report)
    assert summary["score"] == 100.0
    assert summary["listed"] is True
    assert summary["mandatory_failed"] is False


def test_score_5_of_6_not_listed() -> None:
    report = [{"status": "Satisfied", "mandatory": False} for _ in range(5)]
    report.append({"status": "Not satisfied", "mandatory": False})
    summary = match.score_report(report)
    assert summary["score"] == 83.3
    assert summary["listed"] is False


def test_score_9_of_10_mandatory_failed_not_listed() -> None:
    report = [{"status": "Satisfied", "mandatory": True} for _ in range(9)]
    report.append({"status": "Not satisfied", "mandatory": True})
    summary = match.score_report(report)
    assert summary["score"] == 90.0
    assert summary["mandatory_failed"] is True
    assert summary["listed"] is False


def test_mandatory_warning_flag() -> None:
    report = [{"status": "Satisfied", "mandatory": True} for _ in range(9)]
    report.append({"status": "Needs verification", "mandatory": True})
    summary = match.score_report(report)
    assert summary["score"] == 90.0
    assert summary["listed"] is True
    assert summary["mandatory_warning"] is True


def test_match_requirements_rules() -> None:
    company = {
        "business": "software development",
        "turnover": 8000000,
        "experience_years": 4,
        "certificates": [
            {"name": "ISO 9001", "expires": "2027-06-30"},
            {"name": "ISO 27001", "expires": "2025-01-01"},
        ],
        "past_projects": ["E-governance portal for state"],
    }
    reqs = [
        {"type": "turnover", "text": "Min turnover 50L", "page": 1, "mandatory": True, "value": 5000000},
        {"type": "experience", "text": "Min 5 yrs exp", "page": 1, "mandatory": True, "value": 5},
        {"type": "certificate", "text": "ISO 9001", "page": 2, "mandatory": True, "value": "ISO 9001"},
        {"type": "certificate", "text": "ISO 27001", "page": 2, "mandatory": True, "value": "ISO 27001"},
        {"type": "other", "text": "EMD Rs 50,000", "page": 3, "mandatory": False, "value": None},
    ]
    report = match.match_requirements(reqs, company, today=date(2026, 12, 28))
    assert [r["status"] for r in report] == [
        "Satisfied",
        "Not satisfied",
        "Satisfied",
        "Not satisfied",
        "Needs verification",
    ]


def test_discover_no_duplicates_and_domain_filter(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "test-key")
    storage.save_json("company.json", {"business": "software", "state": "Tamil Nadu"})

    fake_results = {
        "results": [
            {"url": "https://tenders.tn.gov.in/t1", "title": "TN Tender 1"},
            {"url": "https://eprocure.gov.in/t2", "title": "Central Tender 2"},
            {"url": "https://nic.in/t3", "title": "NIC Tender 3"},
            {"url": "https://evil-site.com/fake.gov.in", "title": "Fake"},
        ]
    }
    mock_client = MagicMock()
    mock_client.search.return_value = fake_results

    with patch.object(discover, "TavilyClient", return_value=mock_client):
        first_run = discover.discover_tenders()
        second_run = discover.discover_tenders()

    assert len(first_run) == 3
    assert second_run == []
    seen = storage.load_json("seen.json")
    assert set(seen.keys()) == {
        "https://tenders.tn.gov.in/t1",
        "https://eprocure.gov.in/t2",
        "https://nic.in/t3",
    }


def test_extract_clause_verification_on_pdf() -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "1. Minimum annual turn-\nover of Rs. 50 Lakhs required.")
    pdf_bytes = doc.tobytes()
    doc.close()

    mock_llm_output = [
        {
            "type": "turnover",
            "text": "Minimum annual turnover of Rs. 50 Lakhs required.",
            "page": 1,
            "mandatory": True,
            "value": 5000000,
        },
        {
            "type": "experience",
            "text": "Hallucinated clause not on page.",
            "page": 1,
            "mandatory": True,
            "value": 3,
        },
    ]

    with patch.object(extract, "ask_llm_json", return_value=mock_llm_output):
        reqs = extract.extract_requirements(pdf_bytes)

    assert len(reqs) == 2
    assert reqs[0]["verified"] is True
    assert reqs[1]["verified"] is False


def test_worker_page_change_and_offline_resilience(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage.save_json(
        "watchlist.json",
        [
            {"url": "https://tenders.tn.gov.in/t1", "title": "TN Tender 1"},
            {"url": "https://offline.gov.in/t2", "title": "Offline Tender"},
        ],
    )

    resp_v1 = MagicMock(text="<html><body><p>Last Date: 10 Jan 2027</p></body></html>")
    resp_v1.raise_for_status = MagicMock()

    resp_v2 = MagicMock(text="<html><body><p>Last Date: 20 Jan 2027</p></body></html>")
    resp_v2.raise_for_status = MagicMock()

    def fake_get_run1(url: str, timeout: int = 15):
        if "offline" in url:
            raise requests.ConnectionError("No internet")
        return resp_v1

    def fake_get_run2(url: str, timeout: int = 15):
        if "offline" in url:
            raise requests.ConnectionError("No internet")
        return resp_v2

    with patch.object(worker.requests, "get", side_effect=fake_get_run1):
        alerts_1 = worker.run_watchlist_check()

    # First run: offline tender raises load_failed, valid tender records initial hash
    assert any(a["type"] == "load_failed" for a in alerts_1)
    assert not any(a["type"] == "page_changed" for a in alerts_1)

    with patch.object(worker.requests, "get", side_effect=fake_get_run2):
        alerts_2 = worker.run_watchlist_check()

    assert any(a["type"] == "page_changed" for a in alerts_2)
