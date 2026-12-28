"""Tamil Nadu eProcurement (tntenders.gov.in) public status checking and application tracking helpers."""

from __future__ import annotations

import logging
import re
import time
import uuid
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import requests

from storage import (
    get_application_by_id,
    get_application_by_url,
    now_ist_iso,
    upsert_application,
)

logger = logging.getLogger(__name__)

PORTAL_DOMAIN = "tntenders.gov.in"
DEFAULT_TIMEOUT_SECONDS = 15
DEFAULT_MAX_RETRIES = 2
MANUAL_CHECK_COOLDOWN_SECONDS = 60

APPLICATION_STATUSES: tuple[str, ...] = (
    "Draft Approved",
    "Ready to Submit",
    "Submitted",
    "Under Technical Evaluation",
    "Technically Qualified",
    "Financial Bid Opened",
    "Awarded",
    "Rejected",
    "Withdrawn",
)

PUBLIC_TENDER_STATUSES: tuple[str, ...] = (
    "Unknown",
    "Active",
    "Corrigendum Issued",
    "Technical Evaluation",
    "Financial Evaluation",
    "Awarded",
    "Cancelled",
    "Check Manually",
)

TERMINAL_APPLICATION_STATUSES: frozenset[str] = frozenset(
    {"Awarded", "Rejected", "Withdrawn"}
)

_MANUAL_AUTH_MARKERS: tuple[str, ...] = (
    "captcha",
    "enter the text shown",
    "digital signature",
    "dsc login",
    "user login",
    "bidder login",
    "please login",
    "enter otp",
    "one time password",
    "session expired",
    "your session has expired",
    "access denied",
)

_TENDER_ID_PATTERN = re.compile(r"\b20\d{2}_[A-Za-z0-9]+_\d+_\d+\b")

# Ordered from most specific / latest stage to earliest stage.
_STAGE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Cancelled", ("tender cancelled", "bid cancelled", "retendered", "withdrawn by department")),
    ("Awarded", ("award of contract", "aoc published", "contract awarded", "summary of aoc")),
    ("Financial Evaluation", ("financial bid opening", "financial evaluation", "boq comparative chart")),
    ("Technical Evaluation", ("technical bid opening", "technical evaluation", "technical scrutiny")),
    ("Corrigendum Issued", ("corrigendum", "addendum published", "date extension")),
    ("Active", ("bid submission end date", "online bid submission", "published date")),
)


def is_tntenders_url(url: str) -> bool:
    """Return True if URL uses http(s) and points to tntenders.gov.in."""
    raw = str(url or "").strip()
    if not raw:
        return False
    try:
        parsed = urlparse(raw)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    hostname = (parsed.hostname or "").lower().rstrip(".")
    return hostname == PORTAL_DOMAIN or hostname.endswith(f".{PORTAL_DOMAIN}")


def has_valid_tracking_info(application: dict[str, Any]) -> bool:
    """Return True if an application record has a valid TN eProcurement URL."""
    return is_tntenders_url(str(application.get("tender_url", "")))


def is_eligible_for_auto_check(application: dict[str, Any]) -> bool:
    """Return True if an application should be checked by the background worker."""
    if not has_valid_tracking_info(application):
        return False
    status = str(application.get("application_status", "")).strip()
    return status not in TERMINAL_APPLICATION_STATUSES


def can_run_manual_check(
    application: dict[str, Any],
    cooldown_seconds: int = MANUAL_CHECK_COOLDOWN_SECONDS,
    now_iso: str | None = None,
) -> tuple[bool, int]:
    """Check whether a manual refresh is allowed under rate-limiting cooldown."""
    last_check_raw = str(application.get("last_public_check") or "").strip()
    if not last_check_raw:
        return True, 0
    try:
        last_dt = datetime.fromisoformat(last_check_raw)
        current_dt = datetime.fromisoformat(now_iso) if now_iso else datetime.fromisoformat(now_ist_iso())
        elapsed = (current_dt - last_dt).total_seconds()
    except ValueError:
        return True, 0

    if elapsed < cooldown_seconds:
        remaining = max(1, int(round(cooldown_seconds - elapsed)))
        return False, remaining
    return True, 0


def requires_manual_verification(raw_html: str) -> bool:
    """Detect CAPTCHA, OTP, login, DSC, or session-expired pages."""
    lowered = str(raw_html or "").lower()
    return any(marker in lowered for marker in _MANUAL_AUTH_MARKERS)


def detect_public_stage(visible_text: str) -> str:
    """Conservatively detect public tender stage from visible text."""
    lowered = str(visible_text or "").lower()
    if not lowered.strip():
        return "Unknown"
    for stage, keywords in _STAGE_KEYWORDS:
        if any(keyword in lowered for keyword in keywords):
            return stage
    return "Unknown"


def extract_tender_id(visible_text: str) -> str | None:
    """Extract a standard NICGEP tender ID if clearly present in visible text."""
    match = _TENDER_ID_PATTERN.search(str(visible_text or ""))
    return match.group(0) if match else None


def check_public_tender_status(
    url: str,
    previous_hash: str | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> dict[str, Any]:
    """Fetch a public tntenders.gov.in page politely without bypassing any portal controls.

    Never raises for network/portal errors; returns a structured verification result.
    """
    checked_at = now_ist_iso()
    if not is_tntenders_url(url):
        return {
            "check_state": "invalid_url",
            "public_tender_status": None,
            "content_hash": None,
            "tender_id": None,
            "changed": False,
            "message": "URL is not a valid tntenders.gov.in link.",
            "checked_at": checked_at,
        }

    # Lazy import to reuse worker's existing HTML normalization and hashing without circular import.
    from worker import hash_text, strip_html_visible_text

    last_error: str = ""
    response: requests.Response | None = None
    attempts = max(1, max_retries + 1)

    for attempt in range(attempts):
        try:
            resp = requests.get(
                url,
                timeout=timeout,
                headers={"User-Agent": "TenderMind-PublicStatusChecker/1.0"},
            )
            if resp.status_code in (401, 403):
                return {
                    "check_state": "manual_required",
                    "public_tender_status": "Check Manually",
                    "content_hash": None,
                    "tender_id": None,
                    "changed": False,
                    "message": f"Portal restricted access (HTTP {resp.status_code}). Please check manually in your browser.",
                    "checked_at": checked_at,
                }
            if resp.status_code >= 500 and attempt < attempts - 1:
                last_error = f"HTTP {resp.status_code}"
                time.sleep(min(2.0, 0.5 * (attempt + 1)))
                continue
            resp.raise_for_status()
            response = resp
            break
        except requests.RequestException as exc:
            last_error = str(exc)
            logger.warning(
                "TN eProcurement check failed (attempt %d/%d) for %s: %s",
                attempt + 1,
                attempts,
                url,
                exc,
            )
            if attempt < attempts - 1:
                time.sleep(min(2.0, 0.5 * (attempt + 1)))

    if response is None:
        return {
            "check_state": "load_failed",
            "public_tender_status": None,
            "content_hash": None,
            "tender_id": None,
            "changed": False,
            "message": f"Could not reach portal: {last_error or 'unknown error'}",
            "checked_at": checked_at,
        }

    raw_html = response.text or ""
    if requires_manual_verification(raw_html):
        return {
            "check_state": "manual_required",
            "public_tender_status": "Check Manually",
            "content_hash": None,
            "tender_id": None,
            "changed": False,
            "message": "Portal requested login, OTP, DSC, or CAPTCHA verification. Please verify manually in your browser.",
            "checked_at": checked_at,
        }

    visible_text = strip_html_visible_text(raw_html)
    content_hash = hash_text(visible_text)
    detected_stage = detect_public_stage(visible_text)
    tender_id = extract_tender_id(visible_text)
    changed = bool(previous_hash and previous_hash != content_hash)

    return {
        "check_state": "hash_changed" if changed else "ok",
        "public_tender_status": detected_stage,
        "content_hash": content_hash,
        "tender_id": tender_id,
        "changed": changed,
        "message": (
            "Public portal content changed since the previous verified check."
            if changed
            else "Public portal page verified with no content change detected."
        ),
        "checked_at": checked_at,
    }


def _append_history(
    record: dict[str, Any],
    field: str,
    old_value: Any,
    new_value: Any,
    source: str,
    note: str = "",
    timestamp: str | None = None,
) -> None:
    history = record.setdefault("history", [])
    history.append(
        {
            "timestamp": timestamp or now_ist_iso(),
            "source": source,
            "field": field,
            "old_value": old_value,
            "new_value": new_value,
            "note": note,
        }
    )


def create_or_sync_from_approval(tender_entry: dict[str, Any]) -> dict[str, Any]:
    """Create or update a tracked application record from an approved tender entry."""
    url = str(tender_entry.get("url", "")).strip()
    if not url:
        raise ValueError("Tender entry must include a valid URL.")

    title = str(tender_entry.get("title", "")).strip() or url
    approved_by = tender_entry.get("approved_by")
    approved_at = tender_entry.get("approved_at")
    timestamp = now_ist_iso()

    existing = get_application_by_url(url)
    if existing is not None:
        record = dict(existing)
        record["tender_title"] = title
        record["approved_by"] = approved_by
        record["approved_at"] = approved_at
        if str(record.get("application_status", "")).strip() != "Draft Approved" and not record.get("bid_reference_id"):
            old_status = record.get("application_status")
            record["application_status"] = "Draft Approved"
            _append_history(
                record,
                "application_status",
                old_status,
                "Draft Approved",
                source="approval_handoff",
                note=f"Approved by {approved_by}" if approved_by else "Synced from Proposal & Approval.",
                timestamp=timestamp,
            )
        upsert_application(record)
        return record

    record = {
        "id": str(uuid.uuid4()),
        "portal": PORTAL_DOMAIN if is_tntenders_url(url) else "other",
        "tender_url": url,
        "tender_title": title,
        "tender_id": None,
        "bid_reference_id": None,
        "approved_by": approved_by,
        "approved_at": approved_at,
        "application_status": "Draft Approved",
        "public_tender_status": "Unknown",
        "public_check_state": "not_checked",
        "last_public_check": None,
        "last_public_message": "",
        "last_public_hash": None,
        "next_deadline": None,
        "notes": "",
        "history": [],
    }
    _append_history(
        record,
        "application_status",
        None,
        "Draft Approved",
        source="approval_handoff",
        note=f"Approved by {approved_by}" if approved_by else "Added from Proposal & Approval.",
        timestamp=timestamp,
    )
    upsert_application(record)
    return record


def record_application_status_update(
    application_id: str,
    new_status: str,
    note: str = "",
    source: str = "user",
    bid_reference_id: str | None = None,
    tender_id: str | None = None,
    next_deadline: str | None = None,
) -> dict[str, Any]:
    """Update private bidder-specific application status and metadata with audit history."""
    if new_status not in APPLICATION_STATUSES:
        raise ValueError(f"Unsupported application status: {new_status}")

    existing = get_application_by_id(application_id)
    if existing is None:
        raise ValueError(f"Tracked application not found: {application_id}")

    record = dict(existing)
    timestamp = now_ist_iso()

    old_status = record.get("application_status")
    clean_note = str(note or "").strip()
    if old_status != new_status:
        record["application_status"] = new_status
        _append_history(
            record,
            "application_status",
            old_status,
            new_status,
            source=source,
            note=clean_note,
            timestamp=timestamp,
        )
    elif clean_note:
        _append_history(
            record,
            "note",
            None,
            clean_note,
            source=source,
            note=clean_note,
            timestamp=timestamp,
        )

    if bid_reference_id is not None:
        record["bid_reference_id"] = bid_reference_id.strip() or None
    if tender_id is not None:
        record["tender_id"] = tender_id.strip() or None
    if next_deadline is not None:
        record["next_deadline"] = next_deadline.strip() or None
    if clean_note:
        record["notes"] = clean_note

    upsert_application(record)
    return record


def apply_public_check_result(
    application_id: str,
    check_result: dict[str, Any],
    source: str = "worker_public_check",
) -> tuple[dict[str, Any], bool]:
    """Persist a public portal verification result.

    Only updates public_tender_status and history when a genuine, verified change occurred.
    Never treats load_failed or manual_required as a status change.
    Returns (updated_record, verified_change_detected).
    """
    existing = get_application_by_id(application_id)
    if existing is None:
        raise ValueError(f"Tracked application not found: {application_id}")

    record = dict(existing)
    state = str(check_result.get("check_state", "load_failed"))
    checked_at = check_result.get("checked_at") or now_ist_iso()
    message = str(check_result.get("message", "")).strip()

    record["last_public_check"] = checked_at
    record["public_check_state"] = state
    record["last_public_message"] = message

    if state in ("load_failed", "invalid_url"):
        upsert_application(record)
        return record, False

    if state == "manual_required":
        old_public = record.get("public_tender_status")
        if old_public != "Check Manually":
            record["public_tender_status"] = "Check Manually"
            _append_history(
                record,
                "public_tender_status",
                old_public,
                "Check Manually",
                source=source,
                note=message,
                timestamp=checked_at,
            )
        upsert_application(record)
        return record, False

    # Verified public page ("ok" or "hash_changed")
    new_hash = check_result.get("content_hash")
    detected_stage = check_result.get("public_tender_status")
    tender_id = check_result.get("tender_id")
    if tender_id and not record.get("tender_id"):
        record["tender_id"] = tender_id

    verified_change = False
    old_public = record.get("public_tender_status")
    if detected_stage and detected_stage != "Unknown" and detected_stage != old_public:
        record["public_tender_status"] = detected_stage
        _append_history(
            record,
            "public_tender_status",
            old_public,
            detected_stage,
            source=source,
            note=message,
            timestamp=checked_at,
        )
        verified_change = True
    elif state == "hash_changed":
        _append_history(
            record,
            "public_portal_content",
            record.get("last_public_hash"),
            new_hash,
            source=source,
            note=message,
            timestamp=checked_at,
        )
        verified_change = True

    if new_hash:
        record["last_public_hash"] = new_hash

    upsert_application(record)
    return record, verified_change
