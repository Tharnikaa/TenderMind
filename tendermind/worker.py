"""Background worker for 6-hour tender discovery and watchlist page-change monitoring."""

from __future__ import annotations

import hashlib
import html
import re
from typing import Any

import requests
from apscheduler.schedulers.blocking import BlockingScheduler

from discover import discover_tenders
from storage import append_alert, load_json, now_ist_iso, save_json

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


def run_discovery_job() -> list[dict[str, str]]:
    """Run tender discovery and raise alerts for newly found links."""
    try:
        new_tenders = discover_tenders()
    except Exception as exc:
        append_alert("", "discovery_error", f"Discovery failed: {exc}")
        return []

    for item in new_tenders:
        append_alert(
            item["url"],
            "new_tender",
            f"New tender found: {item['title']}",
        )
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


def run_once() -> None:
    """Execute one full discovery + watchlist monitoring cycle."""
    run_discovery_job()
    run_watchlist_check()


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
