"""Unit tests for TenderMind prototype modules."""

from __future__ import annotations

import re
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
import draft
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
    report = [{"status": "Satisfied", "mandatory": False} for _ in range(4)]
    report.extend([{"status": "Not satisfied", "mandatory": False} for _ in range(2)])
    summary = match.score_report(report)
    assert summary["score"] == 66.7
    assert summary["listed"] is False

    # Exactly 75.0% (3 of 4) qualifies when no mandatory requirements fail
    report_75 = [{"status": "Satisfied", "mandatory": False} for _ in range(3)]
    report_75.append({"status": "Not satisfied", "mandatory": False})
    summary_75 = match.score_report(report_75)
    assert summary_75["score"] == 75.0
    assert summary_75["listed"] is True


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
        "Check manually",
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
        result = extract.extract_requirements_with_stats(pdf_bytes)

    assert len(result["requirements"]) == 1
    assert result["requirements"][0]["verified"] is True
    assert result["requirements"][0]["requirement_id"] == "REQ-001"
    assert len(result["rejected"]) == 1
    assert result["rejected"][0]["verified"] is False
    assert result["rejected"][0]["validation_status"] == "rejected"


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


def test_storage_auto_init_and_upsert(isolated_data_dir: Path) -> None:
    assert storage.load_json("seen.json") == {}
    assert storage.load_json("results.json") == []
    assert storage.load_json("watchlist.json") == []
    assert storage.load_json("dates.json") == {}
    assert storage.load_json("alerts.json") == []
    assert (isolated_data_dir / "results.json").exists()

    entry_v1 = {
        "url": "https://tenders.tn.gov.in/t1",
        "title": "TN Tender 1",
        "report": [],
        "checklist": [],
        "draft": "",
        "approved_by": None,
        "approved_at": None,
    }
    storage.upsert_result(entry_v1)
    entry_v2 = {**entry_v1, "draft": "Updated draft", "approved_by": "Tharnikaa"}
    results = storage.upsert_result(entry_v2)
    assert len(results) == 1
    assert results[0]["draft"] == "Updated draft"
    assert results[0]["approved_by"] == "Tharnikaa"


def test_match_edge_cases_and_similar_work() -> None:
    company = {
        "business": "software development",
        "turnover": None,
        "experience_years": 4,
        "certificates": [
            {"name": "ISO 9001", "expires": "2024-01-01"},
            {"name": "ISO 9001", "expires": "2027-06-30"},
        ],
        "past_projects": ["Built state e-governance portal"],
    }
    reqs = [
        {"type": "turnover", "text": "Turnover 50L", "page": 1, "mandatory": True, "value": 5000000},
        {"type": "experience", "text": "Unclear years", "page": 1, "mandatory": False, "value": "five"},
        {"type": "certificate", "text": "ISO 9001", "page": 2, "mandatory": True, "value": "ISO 9001"},
        {"type": "similar_work", "text": "Prior e-governance portal", "page": 3, "mandatory": True, "value": None},
    ]

    with patch.object(match, "ask_llm_json", return_value={"status": "Satisfied", "reason": "Matches past project"}):
        report = match.match_requirements(reqs, company, today=date(2026, 12, 28))

    assert [r["status"] for r in report] == [
        "Missing",
        "Needs verification",
        "Satisfied",
        "Satisfied",
    ]

    with patch.object(match, "ask_llm_json", side_effect=RuntimeError("API down")):
        fallback_report = match.match_requirements([reqs[3]], company, today=date(2026, 12, 28))
    assert fallback_report[0]["status"] == "Needs verification"


def test_draft_generation_grounded() -> None:
    tender = {
        "title": "State Portal Tender",
        "url": "https://tenders.tn.gov.in/t1",
        "report": [
            {"type": "turnover", "text": "Min 50L", "page": 1, "mandatory": True, "value": 5000000, "status": "Satisfied"}
        ],
    }
    company = {"name": "Sample Tech Pvt Ltd", "turnover": 8000000}
    mock_response = {
        "checklist": ["Attach audited balance sheet for Rs. 80,00,000 turnover"],
        "draft": "Dear Sir/Madam, Sample Tech Pvt Ltd submits this bid.",
    }
    with patch.object(draft, "ask_llm_json", return_value=mock_response) as mock_llm:
        output = draft.generate_draft_and_checklist(tender, company=company)

    assert output["checklist"] == ["Attach audited balance sheet for Rs. 80,00,000 turnover"]
    assert "Sample Tech Pvt Ltd" in output["draft"]
    prompt_sent = mock_llm.call_args[0][0]
    assert "Sample Tech Pvt Ltd" in prompt_sent


def test_no_api_keys_in_repo() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    key_patterns = [
        re.compile(r"AIza[0-9A-Za-z\-_]{35}"),
        re.compile(r"tvly-[0-9A-Za-z\-_]{20,}"),
    ]
    skip_dirs = {".git", ".pytest_cache", "__pycache__", ".venv", "venv"}

    for path in repo_root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in skip_dirs for part in path.parts):
            continue
        if path.name == ".env" or path.suffix in {".env", ".pyc", ".png", ".jpg", ".pdf"}:
            continue
        content = path.read_text(encoding="utf-8", errors="ignore")
        for pattern in key_patterns:
            assert not pattern.search(content), f"Potential API key found in {path}"


def test_other_excluded_from_score_and_unverified_clause() -> None:
    report = [{"type": "turnover", "status": "Satisfied", "mandatory": True} for _ in range(5)]
    report.append({"type": "other", "status": "Check manually", "mandatory": False})
    summary = match.score_report(report)
    assert summary["score"] == 100.0
    assert summary["total"] == 5
    assert summary["listed"] is True

    company = {"turnover": 8000000}
    unverified_req = {
        "type": "turnover",
        "text": "Hallucinated turnover",
        "page": 1,
        "mandatory": True,
        "value": 5000000,
        "verified": False,
    }
    evaluated = match.evaluate_requirement(unverified_req, company)
    assert evaluated["status"] == "Needs verification"


def test_certificate_normalized_matching_and_missing() -> None:
    company = {"certificates": [{"name": "ISO 9001", "expires": "2027-06-30"}]}
    reqs = [
        {"type": "certificate", "text": "ISO-9001", "page": 1, "mandatory": True, "value": "ISO-9001"},
        {"type": "certificate", "text": "ISO", "page": 1, "mandatory": True, "value": "ISO"},
        {"type": "certificate", "text": "GST registration", "page": 1, "mandatory": True, "value": "GST registration"},
    ]
    report = match.match_requirements(reqs, company, today=date(2026, 12, 28))
    assert [r["status"] for r in report] == ["Satisfied", "Missing", "Missing"]
    summary = match.score_report(report)
    assert summary["mandatory_failed"] is False


def test_scanned_pdf_raises_clear_error() -> None:
    doc = pymupdf.open()
    doc.new_page()
    blank_pdf = doc.tobytes()
    doc.close()

    with pytest.raises(ValueError, match="No selectable text"):
        extract.extract_requirements(blank_pdf)


def test_discover_filters_stale_and_list_pages() -> None:
    assert discover.is_likely_stale_or_list_page(
        "https://tntenders.gov.in/nicgep/app?page=WebTenderStatusLists",
        "Tender Status",
    )
    assert discover.is_likely_stale_or_list_page(
        "https://tntenders.gov.in/nicgep/app?component=%24DirectLink_1&page=DSCInfo",
        "DSC Info",
    )
    assert discover.is_likely_stale_or_list_page(
        "https://www.tnpsc.gov.in/tamil/tender.aspx",
        "TNPSC Listing",
    )
    assert discover.is_likely_stale_or_list_page(
        "https://tnpsc.gov.in/static_pdf/tender/2020_568_tender27052020.pdf",
        "TNPSC 2020",
    )
    assert discover.is_likely_stale_or_list_page(
        "https://fulfilment.gem.gov.in/contract/2026/Feb/GEM_2026_B_7181944/RFP.pdf",
        "GeM RFP",
        today=date(2026, 12, 28),
    )
    assert discover.is_likely_stale_or_list_page(
        "https://tn.gov.in/tender/doc.pdf",
        "State Tender",
        published_date="2026-03-10",
        today=date(2026, 12, 28),
    )
    assert discover.is_likely_stale_or_list_page(
        "https://tn.gov.in/tender/doc.pdf",
        "State Tender",
        content="Published on 14 May 2024. Closed.",
        today=date(2026, 12, 28),
    )
    assert not discover.is_likely_stale_or_list_page(
        "https://rcs.tn.gov.in/uploads/RFQ_NO_3-2026_APPROVED.pdf",
        "RFQ 2026",
        published_date="2026-12-20",
        today=date(2026, 12, 28),
    )


def test_discover_passes_time_range_to_tavily(
    isolated_data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "test-key")
    mock_client = MagicMock()
    mock_client.search.return_value = {"results": []}
    with patch.object(discover, "TavilyClient", return_value=mock_client):
        discover.discover_tenders(
            company={"business": "software", "state": "Tamil Nadu"},
            time_range="month",
        )
    _, kwargs = mock_client.search.call_args
    assert kwargs.get("time_range") == "month"
    assert str(date.today().year) in kwargs.get("query", "")


def test_discover_exact_date_and_deadline_matching() -> None:
    today = date(2026, 12, 28)
    assert discover.extract_dates("Last Date: 10-12-2026") == [date(2026, 12, 10)]
    assert discover.extract_dates("Closing Date: 15 Dec 2026") == [date(2026, 12, 15)]
    assert discover.extract_dates("tender27052020.pdf") == [date(2020, 5, 27)]
    assert discover.extract_dates("End Date: 2027-01-10") == [date(2027, 1, 10)]

    # Same month & year, but exact deadline already passed -> stale!
    assert discover.is_likely_stale_or_list_page(
        "https://tn.gov.in/tender/active_rfp.pdf",
        "State Software RFP",
        content="Bid submission end date: 10-12-2026",
        today=today,
    )
    # Same month & year, exact deadline still in the future -> active!
    assert not discover.is_likely_stale_or_list_page(
        "https://tn.gov.in/tender/active_rfp.pdf",
        "State Software RFP",
        content="Bid submission end date: 31-12-2026",
        today=today,
    )
    # Exact date older than max_age_days in snippet -> stale!
    assert discover.is_likely_stale_or_list_page(
        "https://tn.gov.in/tender/rfp.pdf",
        "Software RFP",
        content="Published on 15 Aug 2026",
        today=today,
    )


def test_worker_ignores_visitor_counter_and_dedupes_dead_link(
    isolated_data_dir: Path,
) -> None:
    storage.save_json(
        "watchlist.json",
        [
            {"url": "https://tenders.tn.gov.in/t1", "title": "TN Tender 1"},
            {"url": "https://dead.gov.in/t2", "title": "Dead Tender"},
        ],
    )
    resp_a = MagicMock(text="<html><body><p>Last Date: 10 Jan 2027</p><p>Visitors: 101</p></body></html>")
    resp_a.raise_for_status = MagicMock()
    resp_b = MagicMock(text="<html><body><p>Last Date: 10 Jan 2027</p><p>Visitors: 102</p></body></html>")
    resp_b.raise_for_status = MagicMock()

    def run1(url: str, timeout: int = 15):
        if "dead" in url:
            raise requests.ConnectionError("404")
        return resp_a

    def run2(url: str, timeout: int = 15):
        if "dead" in url:
            raise requests.ConnectionError("404")
        return resp_b

    with patch.object(worker.requests, "get", side_effect=run1):
        alerts1 = worker.run_watchlist_check()
    assert len([a for a in alerts1 if a["type"] == "load_failed"]) == 1

    with patch.object(worker.requests, "get", side_effect=run2):
        alerts2 = worker.run_watchlist_check()
    assert alerts2 == []


def test_find_pdf_url_detects_iframe_and_dynamic_head_pdf() -> None:
    iframe_resp = MagicMock(
        text='<html><body><iframe src="/docs/tender_nit_2027.pdf"></iframe></body></html>',
        headers={"Content-Type": "text/html"},
    )
    iframe_resp.raise_for_status = MagicMock()
    with patch.object(discover.requests, "get", return_value=iframe_resp):
        assert (
            discover.find_pdf_url_on_page("https://example.gov.in/tender/1")
            == "https://example.gov.in/docs/tender_nit_2027.pdf"
        )

    dynamic_page = MagicMock(
        text='<html><body><a href="/DownloadServlet?id=42">Download NIT Document</a></body></html>',
        headers={"Content-Type": "text/html"},
    )
    dynamic_page.raise_for_status = MagicMock()
    head_resp = MagicMock(
        url="https://example.gov.in/DownloadServlet?id=42",
        headers={"Content-Type": "application/pdf"},
    )
    with patch.object(discover.requests, "get", return_value=dynamic_page), patch.object(
        discover.requests, "head", return_value=head_resp
    ):
        assert (
            discover.find_pdf_url_on_page("https://example.gov.in/tender/2")
            == "https://example.gov.in/DownloadServlet?id=42"
        )


def test_worker_auto_analyzes_html_tender_when_no_pdf(
    isolated_data_dir: Path,
) -> None:
    storage.save_json(
        "company.json",
        {
            "name": "Apex Infra",
            "turnover": 50000000,
            "experience_years": 8,
        },
    )
    html_body = (
        "<html><body><h1>Tender Notice 2027</h1>"
        "<p>Bidder must have minimum annual turnover of Rs. 20000000 in the last 3 years.</p>"
        "<p>Bidder must have at least 5 years of experience in civil works.</p>"
        "</body></html>"
    )
    html_resp = MagicMock(
        text=html_body,
        content=html_body.encode("utf-8"),
        headers={"Content-Type": "text/html"},
    )
    html_resp.raise_for_status = MagicMock()

    mock_llm_reqs = [
        {
            "type": "turnover",
            "text": "Bidder must have minimum annual turnover of Rs. 20000000 in the last 3 years.",
            "page": 1,
            "mandatory": True,
            "value": 20000000,
        },
        {
            "type": "experience",
            "text": "Bidder must have at least 5 years of experience in civil works.",
            "page": 1,
            "mandatory": True,
            "value": 5,
        },
    ]

    with patch.object(
        worker,
        "discover_tenders",
        return_value=[{"url": "https://dept.gov.in/tender/html-only", "title": "HTML Tender"}],
    ), patch.object(
        discover.requests, "get", return_value=html_resp
    ), patch(
        "extract.ask_llm_json", return_value=mock_llm_reqs
    ):
        found = worker.run_discovery_job()

    assert len(found) == 1
    results = storage.load_json("results.json", [])
    assert len(results) == 1
    assert results[0]["url"] == "https://dept.gov.in/tender/html-only"
    assert all(r["verified"] is True and r["status"] == "Satisfied" for r in results[0]["report"])

    alerts = storage.load_json("alerts.json", [])
    assert any("100.0% match" in a["message"] for a in alerts)


def test_certificate_matches_compliance_documents_and_deadline_scoring() -> None:
    company = {
        "name": "Kaveri Structural & Civil Works Pvt Ltd",
        "pan": "AADCK4821M",
        "gstin": "33AADCK4821M1Z4",
        "solvency_amount": 2500000,
        "certificates": [{"name": "ISO 9001:2015", "expires": "2027-09-30"}],
        "compliance_documents": {
            "pan_card": {"doc_id": "1"},
            "gst_certificate": {"doc_id": "2"},
            "epfo_registration": {"doc_id": "3"},
            "esic_registration": {"doc_id": "4"},
            "solvency_certificate": {"doc_id": "5"},
            "audited_financial_statements_5yr": {"doc_id": "6"},
        },
        "previous_projects": [
            {
                "project_name": "Polycarbonate Walkway",
                "completion_certificate_doc_id": "c1",
                "performance_certificate_doc_id": "p1",
            }
        ],
    }
    reqs = [
        {"type": "certificate", "value": "PAN", "text": "Permanent Account Number", "mandatory": True, "verified": True},
        {"type": "certificate", "value": "GSTIN", "text": "GSTIN", "mandatory": True, "verified": True},
        {"type": "certificate", "value": "ESI & EPF Registration", "text": "ESI & EPF", "mandatory": True, "verified": True},
        {"type": "certificate", "value": "Solvency Certificate", "text": "Solvency", "mandatory": True, "verified": True},
        {"type": "certificate", "value": "Profit & Loss statement", "text": "P&L", "mandatory": True, "verified": True},
        {"type": "certificate", "value": "Completion Certificate", "text": "Completion", "mandatory": True, "verified": True},
        {"type": "certificate", "value": "Performance Report", "text": "Performance", "mandatory": True, "verified": True},
        {"type": "certificate", "value": "ISO 9001", "text": "ISO 9001", "mandatory": True, "verified": True},
    ]
    report = match.match_requirements(reqs, company, today=date(2027, 1, 1))
    assert all(r["status"] == "Satisfied" for r in report)

    deadline = extract.extract_tender_deadline(
        "xi) Last date and time of closing of online submission of tenders: 23/12/2026 (11:30 Hours)"
    )
    assert deadline == "2026-12-23"

    summary = match.score_report(report, deadline=deadline, today=date(2027, 1, 1))
    assert summary["score"] == 100.0
    assert summary["deadline_passed"] is True
    assert summary["listed"] is False
