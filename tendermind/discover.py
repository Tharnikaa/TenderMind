"""Tender discovery via Tavily search restricted to .gov.in and .nic.in domains."""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import urlparse

from tavily import TavilyClient

from storage import load_json, save_json

ALLOWED_DOMAIN_SUFFIXES = (".gov.in", ".nic.in")
ALLOWED_ROOT_DOMAINS = ("gov.in", "nic.in")


def is_allowed_gov_domain(url: str) -> bool:
    """Return True if the URL hostname belongs to .gov.in or .nic.in."""
    try:
        hostname = (urlparse(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if not hostname:
        return False
    return hostname in ALLOWED_ROOT_DOMAINS or hostname.endswith(ALLOWED_DOMAIN_SUFFIXES)


LIST_PAGE_MARKERS = (
    "webtenderstatuslists",
    "tenderstatus",
    "tender-status",
    "activetenders",
    "closedtenders",
    "frontpage",
)
OLD_YEAR_PATTERN = re.compile(r"(?<!\d)(201\d|202[0-5])(?!\d)")
CURRENT_YEAR_PATTERN = re.compile(r"(?<!\d)(202[6-9]|203\d)(?!\d)")


def is_likely_stale_or_list_page(url: str, title: str) -> bool:
    """Return True if URL/title looks like a portal listing page or an old-year tender."""
    combined = f"{url} {title}".lower()
    if any(marker in combined for marker in LIST_PAGE_MARKERS):
        return True
    if OLD_YEAR_PATTERN.search(combined) and not CURRENT_YEAR_PATTERN.search(combined):
        return True
    return False


def build_query(company: dict[str, Any]) -> str:
    """Build a tender search query from the company's business and state."""
    business = str(company.get("business", "")).strip()
    state = str(company.get("state", "")).strip()
    parts = [p for p in (business, "tender", state, "India", "2026") if p]
    return " ".join(parts)


def discover_tenders(
    company: dict[str, Any] | None = None,
    max_results: int = 10,
) -> list[dict[str, str]]:
    """Search for tenders, filter to .gov.in/.nic.in, deduplicate against seen.json."""
    if company is None:
        company = load_json("company.json", {})

    api_key = os.environ.get("TAVILY_API_KEY")
    if not api_key:
        raise RuntimeError("TAVILY_API_KEY environment variable is not set.")

    query = build_query(company)
    client = TavilyClient(api_key=api_key)
    response = client.search(
        query=query,
        max_results=max_results,
        include_domains=list(ALLOWED_ROOT_DOMAINS),
    )

    seen: dict[str, str] = load_json("seen.json", {})
    newly_found: list[dict[str, str]] = []

    for item in response.get("results", []):
        url = str(item.get("url", "")).strip()
        title = str(item.get("title", "")).strip() or url
        if not url or not is_allowed_gov_domain(url):
            continue
        if is_likely_stale_or_list_page(url, title):
            continue
        if url in seen:
            continue
        seen[url] = title
        newly_found.append({"url": url, "title": title})

    if newly_found:
        save_json("seen.json", seen)

    return newly_found
