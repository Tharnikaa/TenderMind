"""Unit tests for Tamil Nadu eProcurement tracking (Phase 6)."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

TENDERMIND_DIR = Path(__file__).resolve().parent.parent / "tendermind"
if str(TENDERMIND_DIR) not in sys.path:
    sys.path.insert(0, str(TENDERMIND_DIR))

import storage
import tntenders
import worker


@pytest.fixture()
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect storage.DATA_DIR to a temporary directory for each test."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(storage, "DATA_DIR", data_dir)
    return data_dir


def test_is_tntenders_url() -> None:
    assert tntenders.is_tntenders_url("https://www.tntenders.gov.in/nicgep/app") is True
    assert tntenders.is_tntenders_url("https://tntenders.gov.in/nicgep/app?sp=123") is True
    assert tntenders.is_tntenders_url("http://tntenders.gov.in/") is True
    assert tntenders.is_tntenders_url("https://tntenders.gov.in.evil.com/") is False
    assert tntenders.is_tntenders_url("https://example.com/tntenders.gov.in") is False
    assert tntenders.is_tntenders_url("ftp://tntenders.gov.in/file") is False
    assert tntenders.is_tntenders_url("") is False


def test_requires_manual_verification() -> None:
    assert tntenders.requires_manual_verification("<div>Please enter CAPTCHA</div>") is True
    assert tntenders.requires_manual_verification("<p>Your session has expired</p>") is True
    assert tntenders.requires_manual_verification("<span>Enter OTP to continue</span>") is True
    assert tntenders.requires_manual_verification("<span>DSC Login</span>") is True
    assert tntenders.requires_manual_verification("<html>Bid submission end date: 2026-12-31</html>") is False


def test_detect_public_stage_and_tender_id() -> None:
    assert tntenders.detect_public_stage("Summary of AOC published today") == "Awarded"
    assert tntenders.detect_public_stage("Tender cancelled by authority") == "Cancelled"
    assert tntenders.detect_public_stage("Corrigendum issued for dates") == "Corrigendum Issued"
    assert tntenders.detect_public_stage("Nothing relevant here") == "Unknown"
    assert tntenders.extract_tender_id("Ref Tender ID: 2026_TNPSC_123456_1") == "2026_TNPSC_123456_1"
    assert tntenders.extract_tender_id("No ID here") is None


def test_can_run_manual_check_cooldown() -> None:
    app = {"last_public_check": "2026-12-28T18:00:00+05:30"}
    allowed, wait = tntenders.can_run_manual_check(
        app, cooldown_seconds=60, now_iso="2026-12-28T18:00:25+05:30"
    )
    assert allowed is False
    assert wait == 35

    allowed_after, wait_after = tntenders.can_run_manual_check(
        app, cooldown_seconds=60, now_iso="2026-12-28T18:01:05+05:30"
    )
    assert allowed_after is True
    assert wait_after == 0


def test_check_public_tender_status_invalid_url() -> None:
    result = tntenders.check_public_tender_status("https://example.com/tender")
    assert result["check_state"] == "invalid_url"
    assert result["changed"] is False


def test_check_public_tender_status_captcha_and_restricted() -> None:
    resp_403 = MagicMock(status_code=403, text="Forbidden")
    with patch("tntenders.requests.get", return_value=resp_403):
        result = tntenders.check_public_tender_status("https://www.tntenders.gov.in/nicgep/app")
    assert result["check_state"] == "manual_required"
    assert result["public_tender_status"] == "Check Manually"
    assert result["changed"] is False

    resp_captcha = MagicMock(status_code=200, text="<html>Enter CAPTCHA text</html>")
    resp_captcha.raise_for_status.return_value = None
    with patch("tntenders.requests.get", return_value=resp_captcha):
        result = tntenders.check_public_tender_status("https://www.tntenders.gov.in/nicgep/app")
    assert result["check_state"] == "manual_required"
    assert result["changed"] is False


def test_check_public_tender_status_network_failure_and_hash_change() -> None:
    with patch("tntenders.requests.get", side_effect=requests.ConnectionError("boom")):
        with patch("tntenders.time.sleep"):
            failed = tntenders.check_public_tender_status(
                "https://www.tntenders.gov.in/nicgep/app", max_retries=1
            )
    assert failed["check_state"] == "load_failed"
    assert failed["changed"] is False

    resp_ok = MagicMock(
        status_code=200,
        text="<html><body>Tender ID 2026_DEPT_1001_1 Bid submission end date</body></html>",
    )
    resp_ok.raise_for_status.return_value = None
    with patch("tntenders.requests.get", return_value=resp_ok):
        first = tntenders.check_public_tender_status("https://www.tntenders.gov.in/nicgep/app")
    assert first["check_state"] == "ok"
    assert first["public_tender_status"] == "Active"
    assert first["tender_id"] == "2026_DEPT_1001_1"
    assert first["changed"] is False

    with patch("tntenders.requests.get", return_value=resp_ok):
        second = tntenders.check_public_tender_status(
            "https://www.tntenders.gov.in/nicgep/app", previous_hash="old-hash"
        )
    assert second["check_state"] == "hash_changed"
    assert second["changed"] is True


def test_storage_and_lifecycle_separation(isolated_data_dir: Path) -> None:
    assert storage.load_applications() == []
    tender = {
        "url": "https://tntenders.gov.in/nicgep/app?sp=1",
        "title": "State Portal RFP",
        "approved_by": "Manager",
        "approved_at": "2026-12-28T18:00:00+05:30",
    }
    rec = tntenders.create_or_sync_from_approval(tender)
    assert rec["application_status"] == "Draft Approved"
    assert rec["public_tender_status"] == "Unknown"
    assert len(rec["history"]) == 1

    # Failed check must NOT alter public_tender_status or add a history entry.
    after_fail, changed = tntenders.apply_public_check_result(
        rec["id"],
        {"check_state": "load_failed", "message": "timeout", "checked_at": "2026-12-28T18:05:00+05:30"},
    )
    assert changed is False
    assert after_fail["public_tender_status"] == "Unknown"
    assert len(after_fail["history"]) == 1

    # Private update leaves public status intact and records history.
    after_private = tntenders.record_application_status_update(
        rec["id"], "Submitted", note="Ack #123", bid_reference_id="BID-123"
    )
    assert after_private["application_status"] == "Submitted"
    assert after_private["public_tender_status"] == "Unknown"
    assert after_private["bid_reference_id"] == "BID-123"
    assert len(after_private["history"]) == 2

    # Terminal status excludes record from auto checks.
    awarded = tntenders.record_application_status_update(rec["id"], "Awarded")
    assert tntenders.is_eligible_for_auto_check(awarded) is False


def test_worker_deduplication_alerts_and_isolation(isolated_data_dir: Path) -> None:
    rec1 = tntenders.create_or_sync_from_approval(
        {"url": "https://tntenders.gov.in/nicgep/app?sp=10", "title": "TN Tender 10"}
    )
    # Seed a duplicate URL entry directly on disk to verify worker-level per-cycle deduplication.
    current_apps = storage.load_applications()
    current_apps.append(
        {
            "id": "dup-10",
            "portal": "tntenders.gov.in",
            "tender_url": "https://tntenders.gov.in/nicgep/app?sp=10",
            "tender_title": "TN Tender 10 Duplicate",
            "application_status": "Draft Approved",
            "public_tender_status": "Unknown",
            "public_check_state": "not_checked",
            "history": [],
        }
    )
    storage.save_json("applications.json", current_apps)
    rec_term = tntenders.create_or_sync_from_approval(
        {"url": "https://tntenders.gov.in/nicgep/app?sp=20", "title": "Terminal Tender"}
    )
    tntenders.record_application_status_update(rec_term["id"], "Withdrawn")

    called_urls: list[str] = []

    def fake_check(url: str, previous_hash: str | None = None, timeout: int = 15) -> dict:
        called_urls.append(url)
        return {
            "check_state": "ok",
            "public_tender_status": "Corrigendum Issued",
            "content_hash": "hash-v2",
            "tender_id": "2026_TN_10_1",
            "changed": True,
            "message": "Corrigendum found",
            "checked_at": "2026-12-28T18:30:00+05:30",
        }

    with patch("tntenders.check_public_tender_status", side_effect=fake_check):
        alerts = worker.run_tntenders_tracking_check()

    assert called_urls == ["https://tntenders.gov.in/nicgep/app?sp=10"]
    assert len(alerts) == 1
    assert alerts[0]["type"] == "tn_public_update"
    saved = storage.get_application_by_id(rec1["id"])
    assert saved is not None and saved["public_tender_status"] == "Corrigendum Issued"

    # Verify run_once isolates job failures.
    ran: list[str] = []
    with (
        patch("worker.run_discovery_job", side_effect=RuntimeError("discovery boom")),
        patch("worker.run_watchlist_check", side_effect=lambda: ran.append("watchlist")),
        patch("worker.run_tntenders_tracking_check", side_effect=lambda: ran.append("tntenders")),
    ):
        worker.run_once()
    assert ran == ["watchlist", "tntenders"]
