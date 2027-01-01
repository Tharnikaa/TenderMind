"""Background worker for 6-hour tender discovery and watchlist page-change monitoring."""

from __future__ import annotations

import hashlib
import html
import logging
import re
from typing import Any

import requests
from apscheduler.schedulers.blocking import BlockingScheduler

from discover import discover_tenders, fetch_tender_source, find_pdf_url_on_page
from extract import (
    extract_deadline_from_pdf,
    extract_requirements_from_text_with_stats,
    extract_requirements_with_stats,
    extract_tender_deadline,
)
from match import match_requirements, score_report
from storage import append_alert, load_applications, load_json, now_ist_iso, save_json, upsert_result

logger = logging.getLogger(__name__)
REQUEST_TIMEOUT_SECONDS = 15


def strip_html_visible_text(raw_html: str) -> str:
    """Strip script/style blocks, HTML tags, and volatile counters/session tokens."""
    cleaned = re.sub(
        r"<(script|style)\b[^>]*>[\s\S]*?</\1>",
        " ",
        raw_html,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(
        r"\b(visitors?|hits?|views?|pageviews?)\s*:?\s*\d+\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\b(jsessionid|phpsessid|csrftoken|session_id)\s*=\s*[^\s&;]+",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def hash_text(text: str) -> str:
    """Return SHA-256 hex digest of normalized visible text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def analyze_discovered_tender(
    url: str,
    title: str,
    *,
    pdf_url: str = "",
    company: dict[str, Any] | None = None,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
) -> dict[str, Any] | None:
    """Download PDF or fallback HTML text for a tender, extract requirements, and match."""
    clean_url = str(url or "").strip()
    if not clean_url:
        return None

    existing_results: list[dict[str, Any]] = load_json("results.json", [])
    if any(r.get("url") == clean_url for r in existing_results if isinstance(r, dict)):
        return None

    source = fetch_tender_source(clean_url, pdf_url=pdf_url, timeout=timeout)
    if not source:
        return None

    try:
        if source["kind"] == "pdf":
            extraction = extract_requirements_with_stats(source["pdf_bytes"])
            deadline = extract_deadline_from_pdf(source["pdf_bytes"])
        else:
            extraction = extract_requirements_from_text_with_stats(source["text"])
            deadline = extract_tender_deadline(source["text"])
    except Exception as exc:
        logger.warning("Could not extract requirements for %s: %s", clean_url, exc)
        return None

    reqs = extraction["requirements"]
    if company is None:
        company = load_json("company.json", {})
    report = match_requirements(reqs, company)
    entry = {
        "url": clean_url,
        "title": str(title or "").strip() or clean_url,
        "deadline": deadline,
        "report": report,
        "extraction_stats": extraction["stats"],
        "rejected_requirements": extraction["rejected"],
        "checklist": [],
        "draft": "",
        "approved_by": None,
        "approved_at": None,
    }
    upsert_result(entry)
    return entry


def analyze_pending_seen_tenders(
    max_per_run: int = 5,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
) -> list[dict[str, Any]]:
    """Analyze previously discovered tenders in seen.json that are not yet in results.json."""
    seen: dict[str, str] = load_json("seen.json", {})
    results: list[dict[str, Any]] = load_json("results.json", [])
    analyzed_urls = {r.get("url") for r in results if isinstance(r, dict)}
    alerts: list[dict[str, Any]] = load_json("alerts.json", [])
    pdf_by_url = {
        str(a.get("url", "")): str(a.get("pdf_url", "") or "")
        for a in alerts
        if isinstance(a, dict) and a.get("url")
    }
    company = load_json("company.json", {})

    analyzed_entries: list[dict[str, Any]] = []
    for url, title in seen.items():
        if len(analyzed_entries) >= max_per_run:
            break
        if not url or url in analyzed_urls:
            continue
        entry = analyze_discovered_tender(
            url,
            title,
            pdf_url=pdf_by_url.get(url, ""),
            company=company,
            timeout=timeout,
        )
        if entry is not None:
            analyzed_entries.append(entry)
    return analyzed_entries


def run_discovery_job() -> list[dict[str, str]]:
    """Run tender discovery, auto-analyze fetched tenders, and raise alerts for new links."""
    try:
        new_tenders = discover_tenders()
    except Exception as exc:
        append_alert("", "discovery_error", f"Discovery failed: {exc}")
        return []

    company = load_json("company.json", {})
    for item in new_tenders:
        pdf_url = find_pdf_url_on_page(item["url"])
        analyzed = analyze_discovered_tender(
            item["url"],
            item["title"],
            pdf_url=pdf_url,
            company=company,
        )
        if analyzed is not None:
            summary = score_report(analyzed.get("report", []))
            msg = f"New tender found ({summary['score']}% match): {item['title']}"
        else:
            msg = f"New tender found: {item['title']}"
        append_alert(
            item["url"],
            "new_tender",
            msg,
            pdf_url=pdf_url,
        )

    analyze_pending_seen_tenders()
    return new_tenders


def run_watchlist_check(timeout: int = REQUEST_TIMEOUT_SECONDS) -> list[dict[str, Any]]:
    """Check each watched tender URL for visible-text hash changes or load failures."""
    watchlist: list[dict[str, Any]] = load_json("watchlist.json", [])
    dates: dict[str, dict[str, str]] = load_json("dates.json", {})
    raised_alerts: list[dict[str, Any]] = []

    for item in watchlist:
        url = str(item.get("url", "")).strip()
        title = str(item.get("title", "")).strip() or url
        if not url:
            continue

        try:
            resp = requests.get(url, timeout=timeout)
            resp.raise_for_status()
        except Exception as exc:
            prev_entry = dates.get(url, {})
            if prev_entry.get("status") != "load_failed":
                alert = append_alert(
                    url,
                    "load_failed",
                    f"Could not load {title}: {exc}",
                )
                raised_alerts.append(alert)
            dates[url] = {
                **prev_entry,
                "status": "load_failed",
                "last_checked": now_ist_iso(),
            }
            continue

        visible_text = strip_html_visible_text(resp.text)
        new_hash = hash_text(visible_text)
        prev_entry = dates.get(url, {})
        prev_hash = prev_entry.get("hash")

        if prev_hash and prev_hash != new_hash:
            alert = append_alert(
                url,
                "page_changed",
                f"Page content changed for {title}",
            )
            raised_alerts.append(alert)

        dates[url] = {
            "hash": new_hash,
            "status": "ok",
            "last_checked": now_ist_iso(),
        }

    save_json("dates.json", dates)
    return raised_alerts


def run_tntenders_tracking_check(
    timeout: int = REQUEST_TIMEOUT_SECONDS,
) -> list[dict[str, Any]]:
    """Check eligible tracked tntenders.gov.in applications for verified public updates."""
    from tntenders import (
        apply_public_check_result,
        check_public_tender_status,
        is_eligible_for_auto_check,
    )

    applications = load_applications()
    checked_urls: set[str] = set()
    raised_alerts: list[dict[str, Any]] = []

    for app in applications:
        app_id = str(app.get("id", "")).strip()
        url = str(app.get("tender_url", "")).strip()
        title = str(app.get("tender_title", "")).strip() or url
        if not app_id or not is_eligible_for_auto_check(app):
            continue
        if url in checked_urls:
            continue
        checked_urls.add(url)

        prev_state = str(app.get("public_check_state", "")).strip()
        try:
            check_result = check_public_tender_status(
                url,
                previous_hash=app.get("last_public_hash"),
                timeout=timeout,
            )
            updated, verified_change = apply_public_check_result(
                app_id,
                check_result,
                source="worker_public_check",
            )
            new_state = str(updated.get("public_check_state", "")).strip()
            if verified_change:
                alert = append_alert(
                    url,
                    "tn_public_update",
                    f"TN eProcurement update for {title}: {updated.get('public_tender_status', 'Updated')}",
                )
                raised_alerts.append(alert)
            elif new_state in ("manual_required", "load_failed") and prev_state != new_state:
                reason = (
                    "manual login/CAPTCHA verification required"
                    if new_state == "manual_required"
                    else "portal could not be reached"
                )
                alert = append_alert(
                    url,
                    "tn_check_manual",
                    f"Manual check needed for {title}: {reason}",
                )
                raised_alerts.append(alert)
        except Exception as exc:
            logger.exception("Error checking tracked TN application %s (%s): %s", app_id, url, exc)

    return raised_alerts


def run_once() -> None:
    """Execute one full discovery, watchlist, and TN eProcurement tracking cycle."""
    for name, job in (
        ("discovery", run_discovery_job),
        ("watchlist", run_watchlist_check),
        ("tntenders_tracking", run_tntenders_tracking_check),
    ):
        try:
            job()
        except Exception as exc:
            logger.exception("Background job '%s' failed: %s", name, exc)


def main() -> None:
    """Run immediately at startup, then every 6 hours."""
    print("TenderMind worker started. Running initial check...")
    run_once()
    scheduler = BlockingScheduler()
    scheduler.add_job(run_once, "interval", hours=6)
    print("Scheduled next checks every 6 hours. Press Ctrl+C to stop.")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        print("TenderMind worker stopped.")


if __name__ == "__main__":
    main()
