"""Tender discovery via Tavily search restricted to .gov.in and .nic.in domains."""

from __future__ import annotations

import html
import os
import re
from datetime import date, datetime
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from tavily import TavilyClient

from storage import load_json, save_json

ALLOWED_DOMAIN_SUFFIXES = (".gov.in", ".nic.in")
ALLOWED_ROOT_DOMAINS = ("gov.in", "nic.in")
DEFAULT_TIME_RANGE = "month"
DEFAULT_MAX_AGE_DAYS = 90

LIST_PAGE_MARKERS = (
    "webtenderstatuslists",
    "tenderstatus",
    "tender-status",
    "activetenders",
    "closedtenders",
    "frontpage",
    "dscinfo",
    "tender.aspx",
    "noticeboard",
    "corrigendumlist",
    "archive",
    "archived",
    "press-release",
    "pressrelease",
    "press release",
)
OLD_YEAR_PATTERN = re.compile(r"(?<!\d)(201\d|202[0-5])(?!\d)")
CURRENT_YEAR_PATTERN = re.compile(r"(?<!\d)(202[6-9]|203\d)(?!\d)")
_MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_URL_YEAR_MONTH_RE = re.compile(
    r"/(20\d{2})[/_\-%2f]+(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|0?[1-9]|1[0-2])(?:[/_\-%2f]|$)",
    re.IGNORECASE,
)
_MONTH_NAMES_RE = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_ISO_DATE_RE = re.compile(r"(?<!\d)(20\d{2})[-/.](0?[1-9]|1[0-2])[-/.](0?[1-9]|[12]\d|3[01])(?!\d)")
_DMY_DATE_RE = re.compile(r"(?<!\d)(0?[1-9]|[12]\d|3[01])[-/.](0?[1-9]|1[0-2])[-/.](20\d{2})(?!\d)")
_DMY_TEXT_RE = re.compile(rf"(?<!\d)(0?[1-9]|[12]\d|3[01])\s+({_MONTH_NAMES_RE})[,\s]+(20\d{{2}})(?!\d)", re.IGNORECASE)
_MDY_TEXT_RE = re.compile(rf"\b({_MONTH_NAMES_RE})\s+(0?[1-9]|[12]\d|3[01])[,\s]+(20\d{{2}})(?!\d)", re.IGNORECASE)
_COMPACT_DMY_RE = re.compile(r"(?<!\d)(0[1-9]|[12]\d|3[01])(0[1-9]|1[0-2])(20\d{2})(?!\d)")
_DEADLINE_CONTEXT_RE = re.compile(
    r"(?:last\s+date|closing\s+date|due\s+date|end\s+date|bid\s+submission\s+end|submission\s+deadline|closes?\s+on|valid\s+till|valid\s+until)\s*[:\-–]?\s*(?:is\s+)?(.{0,40})",
    re.IGNORECASE,
)


def is_allowed_gov_domain(url: str) -> bool:
    """Return True if the URL hostname belongs to .gov.in or .nic.in."""
    try:
        hostname = (urlparse(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if not hostname:
        return False
    return hostname in ALLOWED_ROOT_DOMAINS or hostname.endswith(ALLOWED_DOMAIN_SUFFIXES)


def _is_published_date_stale(
    published_date: str | None,
    check_date: date,
    max_age_days: int,
) -> bool:
    if not published_date:
        return False
    raw = str(published_date).strip()
    if not raw:
        return False
    try:
        pub = datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            pub = date.fromisoformat(raw[:10])
        except ValueError:
            return False
    return (check_date - pub).days > max_age_days


def _has_stale_url_year_month(url: str, check_date: date, max_age_days: int) -> bool:
    match = _URL_YEAR_MONTH_RE.search(url)
    if not match:
        return False
    year = int(match.group(1))
    month_token = match.group(2).lower()
    month = int(month_token) if month_token.isdigit() else _MONTH_MAP.get(month_token, 0)
    if not (1 <= month <= 12):
        return False
    try:
        approx_date = date(year, month, 15)
    except ValueError:
        return False
    return (check_date - approx_date).days > max_age_days


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def extract_dates(text: str) -> list[date]:
    """Extract exact calendar dates from URLs, titles, or snippets."""
    raw = str(text or "")
    found: list[date] = []
    seen_dates: set[date] = set()

    def _add(y: int, m: int, d: int) -> None:
        parsed = _safe_date(y, m, d)
        if parsed and parsed not in seen_dates:
            seen_dates.add(parsed)
            found.append(parsed)

    for m in _ISO_DATE_RE.finditer(raw):
        _add(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    for m in _DMY_DATE_RE.finditer(raw):
        _add(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    for m in _DMY_TEXT_RE.finditer(raw):
        mon = _MONTH_MAP.get(m.group(2).lower(), 0)
        if mon:
            _add(int(m.group(3)), mon, int(m.group(1)))
    for m in _MDY_TEXT_RE.finditer(raw):
        mon = _MONTH_MAP.get(m.group(1).lower(), 0)
        if mon:
            _add(int(m.group(3)), mon, int(m.group(2)))
    for m in _COMPACT_DMY_RE.finditer(raw):
        _add(int(m.group(3)), int(m.group(2)), int(m.group(1)))

    return found


def _has_expired_deadline(text: str, check_date: date) -> bool:
    """Return True if an explicit tender closing/submission deadline date is already past."""
    for match in _DEADLINE_CONTEXT_RE.finditer(str(text or "")):
        dates = extract_dates(match.group(1))
        if dates and max(dates) < check_date:
            return True
    return False


def is_likely_stale_or_list_page(
    url: str,
    title: str,
    content: str = "",
    published_date: str | None = None,
    today: date | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> bool:
    """Return True if URL/title/snippet looks like a portal listing page, info page, or stale tender."""
    check_date = today or date.today()
    combined_url_title = f"{url} {title}".lower()
    if any(marker in combined_url_title for marker in LIST_PAGE_MARKERS):
        return True
    if _is_published_date_stale(published_date, check_date, max_age_days):
        return True
    if _has_expired_deadline(f"{title} {content}", check_date):
        return True

    url_title_dates = extract_dates(f"{url} {title}")
    if url_title_dates and all((check_date - d).days > max_age_days for d in url_title_dates):
        return True

    if _has_stale_url_year_month(url, check_date, max_age_days):
        return True
    if OLD_YEAR_PATTERN.search(combined_url_title) and not CURRENT_YEAR_PATTERN.search(combined_url_title):
        return True
    if content:
        snippet_dates = extract_dates(content)
        if snippet_dates and all((check_date - d).days > max_age_days for d in snippet_dates):
            return True
        snippet = content.lower()
        if OLD_YEAR_PATTERN.search(snippet) and not CURRENT_YEAR_PATTERN.search(snippet):
            return True
    return False


def build_query(company: dict[str, Any], today: date | None = None) -> str:
    """Build a tender search query from the company's business, state, and current year."""
    business = str(company.get("business", "")).strip()
    state = str(company.get("state", "")).strip()
    year = str((today or date.today()).year)
    parts = [p for p in (business, "tender", state, "India", year) if p]
    return " ".join(parts)


def discover_tenders(
    company: dict[str, Any] | None = None,
    max_results: int = 10,
    time_range: str | None = DEFAULT_TIME_RANGE,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> list[dict[str, str]]:
    """Search for recent tenders, filter to .gov.in/.nic.in, deduplicate against seen.json."""
    if company is None:
        company = load_json("company.json", {})

    api_key = os.environ.get("TAVILY_API_KEY")
    if not api_key:
        raise RuntimeError("TAVILY_API_KEY environment variable is not set.")

    query = build_query(company)
    client = TavilyClient(api_key=api_key)
    search_kwargs: dict[str, Any] = {
        "query": query,
        "max_results": max_results,
        "include_domains": list(ALLOWED_ROOT_DOMAINS),
    }
    if time_range:
        search_kwargs["time_range"] = time_range

    response = client.search(**search_kwargs)

    seen: dict[str, str] = load_json("seen.json", {})
    newly_found: list[dict[str, str]] = []
    check_date = date.today()

    for item in response.get("results", []):
        url = str(item.get("url", "")).strip()
        title = str(item.get("title", "")).strip() or url
        content = str(item.get("content", "")).strip()
        published_date = item.get("published_date")
        if not url or not is_allowed_gov_domain(url):
            continue
        if is_likely_stale_or_list_page(
            url,
            title,
            content=content,
            published_date=published_date,
            today=check_date,
            max_age_days=max_age_days,
        ):
            continue
        if url in seen:
            continue
        seen[url] = title
        newly_found.append({"url": url, "title": title})

    if newly_found:
        save_json("seen.json", seen)

    return newly_found


DEFAULT_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}
_PDF_HREF_RE = re.compile(r'<a\b[^>]*href=["\']([^"\']+\.pdf[^"\']*)["\'][^>]*>(.*?)</a>', re.IGNORECASE | re.DOTALL)
_EMBED_PDF_RE = re.compile(
    r'<(?:iframe|embed|object)\b[^>]*\b(?:src|data)=["\']([^"\']+\.pdf[^"\']*)["\']',
    re.IGNORECASE,
)
_ANY_LINK_RE = re.compile(r'<a\b[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', re.IGNORECASE | re.DOTALL)
_TENDER_PDF_HINT_RE = re.compile(r"(tender|nit|rfp|rfq|bid|corrigendum|notice|document|download)", re.IGNORECASE)


def _strip_html_for_extraction(raw_html: str) -> str:
    """Convert raw HTML into clean readable text for LLM requirement extraction."""
    cleaned = re.sub(
        r"<(script|style|noscript)\b[^>]*>[\s\S]*?</\1>",
        " ",
        raw_html,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def find_pdf_url_on_page(page_url: str, timeout: int = 15) -> str:
    """Return a direct PDF URL if page_url is a PDF or links/embeds a tender PDF."""
    if not page_url:
        return ""
    parsed = urlparse(page_url)
    if parsed.path.lower().endswith(".pdf") or ".pdf" in parsed.query.lower():
        return page_url
    try:
        resp = requests.get(page_url, headers=DEFAULT_HTTP_HEADERS, timeout=timeout)
        resp.raise_for_status()
    except Exception:
        return ""
    content_type = resp.headers.get("Content-Type", "").lower()
    if "application/pdf" in content_type:
        return page_url

    candidates: list[tuple[int, str]] = []
    for href, anchor_text in _PDF_HREF_RE.findall(resp.text):
        full_url = urljoin(page_url, href.strip())
        score = 1 if _TENDER_PDF_HINT_RE.search(f"{href} {anchor_text}") else 0
        candidates.append((score, full_url))
    for src in _EMBED_PDF_RE.findall(resp.text):
        full_url = urljoin(page_url, src.strip())
        score = 1 if _TENDER_PDF_HINT_RE.search(src) else 0
        candidates.append((score, full_url))

    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    # Probe dynamic download links without .pdf extension (e.g., DownloadServlet?id=...)
    hint_links: list[str] = []
    for href, anchor_text in _ANY_LINK_RE.findall(resp.text):
        if _TENDER_PDF_HINT_RE.search(f"{href} {anchor_text}"):
            full_url = urljoin(page_url, href.strip())
            if full_url not in hint_links and full_url.startswith(("http://", "https://")):
                hint_links.append(full_url)
        if len(hint_links) >= 3:
            break

    for candidate_url in hint_links:
        try:
            head_resp = requests.head(
                candidate_url,
                headers=DEFAULT_HTTP_HEADERS,
                allow_redirects=True,
                timeout=min(timeout, 5),
            )
            if "application/pdf" in head_resp.headers.get("Content-Type", "").lower():
                return head_resp.url or candidate_url
        except Exception:
            continue

    return ""


def fetch_tender_source(
    page_url: str,
    pdf_url: str = "",
    timeout: int = 15,
) -> dict[str, Any] | None:
    """Fetch tender PDF bytes if available, otherwise fall back to HTML/Tavily text."""
    target_pdf = (pdf_url or "").strip()
    if not target_pdf and page_url:
        target_pdf = find_pdf_url_on_page(page_url, timeout=timeout)

    if target_pdf:
        try:
            resp = requests.get(target_pdf, headers=DEFAULT_HTTP_HEADERS, timeout=timeout)
            resp.raise_for_status()
            ctype = resp.headers.get("Content-Type", "").lower()
            if resp.content and ("pdf" in ctype or resp.content.lstrip().startswith(b"%PDF")):
                return {"kind": "pdf", "pdf_bytes": resp.content, "pdf_url": target_pdf}
        except Exception:
            pass

    visible_text = ""
    if page_url:
        try:
            resp = requests.get(page_url, headers=DEFAULT_HTTP_HEADERS, timeout=timeout)
            resp.raise_for_status()
            visible_text = _strip_html_for_extraction(resp.text)
        except Exception:
            visible_text = ""

    if len(visible_text) < 200 and page_url:
        api_key = os.environ.get("TAVILY_API_KEY")
        if api_key:
            try:
                client = TavilyClient(api_key=api_key)
                extracted = client.extract(urls=[page_url])
                for item in extracted.get("results", []):
                    raw_content = str(item.get("raw_content", "") or "").strip()
                    if len(raw_content) > len(visible_text):
                        visible_text = raw_content
            except Exception:
                pass

    if len(visible_text) >= 100:
        return {"kind": "text", "text": visible_text, "pdf_url": target_pdf}

    return None
