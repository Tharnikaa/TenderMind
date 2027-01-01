"""Shared Stitch-based UI theme and HTML components for TenderMind."""

from __future__ import annotations

import html
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import streamlit as st

STATUS_STYLES: dict[str, tuple[str, str, str]] = {
    "Satisfied": ("#ECFDF5", "#15803D", "#14532D"),
    "Not satisfied": ("#FEF2F2", "#B91C1C", "#7F1D1D"),
    "Missing": ("#F4F4F5", "#52525B", "#27272A"),
    "Needs verification": ("#FFFBEB", "#B45309", "#78350F"),
    # Application & public portal tracking statuses
    "Draft Approved": ("#EFF6FF", "#1D4ED8", "#1E3A8A"),
    "Ready to Submit": ("#EEF2FF", "#4338CA", "#312E81"),
    "Submitted": ("#F0FDFA", "#0F766E", "#134E4A"),
    "Under Technical Evaluation": ("#FFFBEB", "#B45309", "#78350F"),
    "Technical Evaluation": ("#FFFBEB", "#B45309", "#78350F"),
    "Technically Qualified": ("#ECFDF5", "#15803D", "#14532D"),
    "Financial Bid Opened": ("#EFF6FF", "#1D4ED8", "#1E3A8A"),
    "Financial Evaluation": ("#EFF6FF", "#1D4ED8", "#1E3A8A"),
    "Awarded": ("#ECFDF5", "#15803D", "#14532D"),
    "Rejected": ("#FEF2F2", "#B91C1C", "#7F1D1D"),
    "Withdrawn": ("#F4F4F5", "#52525B", "#27272A"),
    "Cancelled": ("#FEF2F2", "#B91C1C", "#7F1D1D"),
    "Active": ("#ECFDF5", "#15803D", "#14532D"),
    "Corrigendum Issued": ("#FFFBEB", "#B45309", "#78350F"),
    "Check Manually": ("#FFFBEB", "#B45309", "#78350F"),
    "Unknown": ("#F4F4F5", "#52525B", "#27272A"),
    "Mapped": ("#ECFDF5", "#15803D", "#14532D"),
    "Approved": ("#ECFDF5", "#15803D", "#14532D"),
    "AI Draft": ("#EEF2FF", "#4338CA", "#312E81"),
    "Information Required": ("#FFFBEB", "#B45309", "#78350F"),
    "Rejected": ("#FEF2F2", "#B91C1C", "#7F1D1D"),
    "Expired": ("#FEF2F2", "#B91C1C", "#7F1D1D"),
}


def inject_stitch_theme() -> None:
    """Inject Stitch TenderMind Procurement Desk fonts, colors, and component styles."""
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Source+Serif+4:wght@500;600;700&family=Inter:wght@400;500;600&family=Source+Code+Pro:wght@400;500;600&display=swap');

        :root {
            --tm-surface: #F7F5F0;
            --tm-surface-low: #F2F1EC;
            --tm-surface-card: #FFFFFF;
            --tm-ink: #14213D;
            --tm-ink-muted: #45464D;
            --tm-saffron: #D97706;
            --tm-outline: #C8C6C2;
            --tm-outline-variant: #E4E2DD;
            --tm-sidebar-bg: #14213D;
            --tm-sidebar-active: #23304D;
            --tm-sidebar-muted: #9EABCE;
        }

        html, body, [class*="css"], .stApp {
            background-color: var(--tm-surface);
            color: var(--tm-ink);
            font-family: 'Inter', sans-serif;
        }

        .block-container {
            max-width: 1120px;
            padding-top: 2rem;
            padding-bottom: 3rem;
        }

        h1, h2, .tm-serif {
            font-family: 'Source Serif 4', Georgia, serif !important;
            color: var(--tm-ink);
            letter-spacing: -0.015em;
        }

        /* Sidebar styling matching Stitch Procurement Desk */
        section[data-testid="stSidebar"] {
            background-color: var(--tm-sidebar-bg);
            border-right: 1px solid var(--tm-sidebar-active);
        }

        section[data-testid="stSidebar"] [data-testid="stSidebarHeader"] {
            padding: 0.75rem 1rem 0.25rem 1rem;
            height: auto;
            min-height: 0;
        }

        section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {
            padding: 0.25rem 1rem 1.75rem 1rem;
        }

        section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {
            gap: 0.32rem;
        }

        section[data-testid="stSidebar"] * {
            color: #F7F5F0;
        }

        section[data-testid="stSidebar"] [data-testid="stSidebarNav"] {
            display: none;
        }

        /* Unified vertical sidebar navigation buttons — strictly left-aligned */
        section[data-testid="stSidebar"] .stButton {
            width: 100%;
            margin: 0;
        }

        section[data-testid="stSidebar"] .stButton > button,
        section[data-testid="stSidebar"] button[data-testid^="stBaseButton"] {
            width: 100% !important;
            display: flex !important;
            flex-direction: row !important;
            justify-content: flex-start !important;
            align-items: center !important;
            gap: 0.7rem !important;
            padding: 0.58rem 0.85rem !important;
            min-height: 2.5rem !important;
            border-radius: 6px !important;
            border: 1px solid transparent !important;
            background-color: transparent !important;
            color: #E2E8F0 !important;
            font-family: 'Inter', sans-serif !important;
            font-size: 0.9rem !important;
            font-weight: 500 !important;
            text-align: left !important;
            box-shadow: none !important;
            transition: background-color 140ms ease, color 140ms ease, border-color 140ms ease;
        }

        section[data-testid="stSidebar"] button[data-testid^="stBaseButton"] > div,
        section[data-testid="stSidebar"] button[data-testid^="stBaseButton"] [data-testid="stMarkdownContainer"] {
            display: flex !important;
            justify-content: flex-start !important;
            align-items: center !important;
            text-align: left !important;
            width: auto !important;
            flex: 0 1 auto !important;
            margin: 0 !important;
            padding: 0 !important;
        }

        section[data-testid="stSidebar"] button[data-testid^="stBaseButton"] span[data-testid="stIconMaterial"] {
            width: 1.3rem !important;
            min-width: 1.3rem !important;
            display: inline-flex !important;
            justify-content: center !important;
            align-items: center !important;
            font-size: 1.15rem !important;
            color: #9EABCE !important;
            margin: 0 !important;
            flex-shrink: 0 !important;
        }

        section[data-testid="stSidebar"] .stButton > button:hover,
        section[data-testid="stSidebar"] button[data-testid^="stBaseButton"]:hover {
            background-color: rgba(35, 48, 77, 0.78) !important;
            color: #FFFFFF !important;
            border-color: rgba(158, 171, 206, 0.16) !important;
        }

        section[data-testid="stSidebar"] button[data-testid^="stBaseButton"]:hover span[data-testid="stIconMaterial"] {
            color: #F7F5F0 !important;
        }

        section[data-testid="stSidebar"] .stButton > button[kind="primary"],
        section[data-testid="stSidebar"] button[data-testid="stBaseButton-primary"] {
            background-color: var(--tm-sidebar-active) !important;
            color: #FFFFFF !important;
            border-color: rgba(217, 119, 6, 0.4) !important;
            border-left: 3px solid var(--tm-saffron) !important;
            font-weight: 600 !important;
        }

        section[data-testid="stSidebar"] button[data-testid="stBaseButton-primary"] span[data-testid="stIconMaterial"] {
            color: var(--tm-saffron) !important;
        }

        section[data-testid="stSidebar"] .stButton > button[kind="primary"]:hover,
        section[data-testid="stSidebar"] button[data-testid="stBaseButton-primary"]:hover {
            background-color: #2A395B !important;
            border-color: rgba(217, 119, 6, 0.6) !important;
            border-left: 3px solid var(--tm-saffron) !important;
        }

        section[data-testid="stSidebar"] .stButton > button p,
        section[data-testid="stSidebar"] button[data-testid^="stBaseButton"] p {
            margin: 0 !important;
            font-size: 0.9rem !important;
            line-height: 1.3 !important;
            white-space: nowrap !important;
            text-align: left !important;
        }

        /* Separate Company Profile section — positioned above bottom with bold contact-round icon */
        section[data-testid="stSidebar"] .st-key-tm_sidebar_profile {
            margin-bottom: 1.5rem;
        }

        section[data-testid="stSidebar"] .st-key-tm_sidebar_profile button[data-testid^="stBaseButton"] {
            background-color: #1B2A4A !important;
            border: 1px solid rgba(158, 171, 206, 0.22) !important;
            padding: 0.68rem 0.85rem !important;
            color: #F7F5F0 !important;
            font-weight: 600 !important;
        }

        section[data-testid="stSidebar"] .st-key-tm_sidebar_profile button[data-testid^="stBaseButton"]:hover {
            background-color: var(--tm-sidebar-active) !important;
            border-color: rgba(217, 119, 6, 0.5) !important;
        }

        section[data-testid="stSidebar"] .st-key-tm_sidebar_profile button[data-testid="stBaseButton-primary"] {
            background-color: var(--tm-sidebar-active) !important;
            border-color: rgba(217, 119, 6, 0.65) !important;
            border-left: 3px solid var(--tm-saffron) !important;
        }

        section[data-testid="stSidebar"] .st-key-tm_sidebar_profile button[data-testid^="stBaseButton"] span[data-testid="stIconMaterial"] {
            font-size: 1.35rem !important;
            font-weight: 600 !important;
            color: var(--tm-saffron) !important;
        }

        /* Cards & containers */
        [data-testid="stVerticalBlockBorderWrapper"] {
            background-color: var(--tm-surface-card);
            border: 1px solid var(--tm-outline-variant) !important;
            border-radius: 6px !important;
        }

        /* Metrics */
        [data-testid="stMetric"] {
            background-color: var(--tm-surface-card);
            border: 1px solid var(--tm-outline-variant);
            border-radius: 6px;
            padding: 0.9rem 1.1rem;
        }

        [data-testid="stMetricLabel"] {
            font-size: 12px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: var(--tm-ink-muted);
        }

        [data-testid="stMetricValue"] {
            font-family: 'Source Code Pro', monospace;
            color: var(--tm-ink);
        }

        /* Primary buttons */
        .stButton > button[kind="primary"] {
            background-color: var(--tm-ink);
            color: #FFFFFF;
            border: 1px solid var(--tm-ink);
            border-radius: 4px;
            font-weight: 500;
        }

        .stButton > button[kind="primary"]:hover {
            background-color: #23304D;
            border-color: #23304D;
        }

        .stButton > button {
            border-radius: 4px;
            border: 1px solid var(--tm-outline);
            background-color: #FFFFFF;
            color: var(--tm-ink);
        }

        /* Custom Stitch utility classes */
        .tm-header {
            border-bottom: 1px solid var(--tm-outline-variant);
            padding-bottom: 1.25rem;
            margin-bottom: 1.75rem;
            display: flex;
            flex-wrap: wrap;
            align-items: flex-end;
            justify-content: space-between;
            gap: 1rem;
        }

        .tm-title {
            font-family: 'Source Serif 4', Georgia, serif;
            font-size: 2.15rem;
            font-weight: 600;
            line-height: 1.2;
            color: var(--tm-ink);
            margin: 0;
        }

        .tm-subtitle {
            font-size: 0.92rem;
            color: var(--tm-ink-muted);
            margin-top: 0.3rem;
        }

        .tm-section-title {
            font-family: 'Source Serif 4', Georgia, serif;
            font-size: 1.35rem;
            font-weight: 600;
            color: var(--tm-ink);
            margin: 0.5rem 0 0.75rem 0;
        }

        .tm-card {
            background-color: #FFFFFF;
            border: 1px solid var(--tm-outline-variant);
            border-radius: 6px;
            padding: 1.1rem 1.25rem;
            margin-bottom: 0.75rem;
            box-sizing: border-box;
            width: 100%;
            max-width: 100%;
        }

        .tm-tender-card {
            display: flex;
            flex-direction: row;
            justify-content: space-between;
            align-items: center;
            gap: 1.25rem;
            overflow: hidden;
        }

        .tm-tender-info {
            flex: 1 1 auto;
            min-width: 0;
        }

        .tm-tender-title {
            font-weight: 600;
            color: var(--tm-ink);
            line-height: 1.35;
            overflow-wrap: anywhere;
            word-break: break-word;
        }

        .tm-tender-url {
            color: var(--tm-ink-muted);
            margin-top: 0.25rem;
            line-height: 1.4;
            overflow-wrap: anywhere;
            word-break: break-word;
        }

        .tm-tender-status {
            flex: 0 0 auto;
            display: flex;
            align-items: center;
            justify-content: flex-end;
        }

        @media (max-width: 640px) {
            .tm-tender-card {
                flex-direction: column;
                align-items: flex-start;
                gap: 0.75rem;
            }

            .tm-tender-status {
                justify-content: flex-start;
            }
        }

        .tm-mono {
            font-family: 'Source Code Pro', monospace;
            font-size: 0.82rem;
        }

        .tm-badge {
            display: inline-flex;
            align-items: center;
            padding: 0.18rem 0.6rem;
            border-radius: 9999px;
            font-size: 0.75rem;
            font-weight: 600;
            letter-spacing: 0.01em;
            white-space: nowrap;
        }

        .tm-seg-bar {
            display: flex;
            height: 8px;
            width: 100%;
            border-radius: 9999px;
            overflow: hidden;
            background-color: var(--tm-surface-low);
            margin: 0.6rem 0 0.35rem 0;
        }

        .tm-alert-card {
            background-color: #FFFFFF;
            border: 1px solid var(--tm-outline-variant);
            border-left-width: 3px;
            border-radius: 6px;
            padding: 0.78rem 1rem;
            margin-bottom: 0.55rem;
            display: flex;
            flex-direction: column;
            gap: 0.32rem;
        }

        .tm-alert-top {
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            gap: 0.75rem;
            flex-wrap: wrap;
        }

        .tm-alert-main {
            display: flex;
            align-items: center;
            gap: 0.55rem;
            flex: 1 1 260px;
            min-width: 0;
            flex-wrap: wrap;
        }

        .tm-alert-title {
            font-size: 0.92rem;
            font-weight: 500;
            color: var(--tm-ink);
            line-height: 1.38;
            overflow-wrap: anywhere;
            word-break: break-word;
        }

        .tm-alert-time {
            font-family: 'Source Code Pro', monospace;
            font-size: 0.75rem;
            color: var(--tm-ink-muted);
            white-space: nowrap;
            flex-shrink: 0;
        }

        .tm-alert-meta {
            display: flex;
            align-items: center;
            gap: 0.6rem;
            font-size: 0.78rem;
            color: var(--tm-ink-muted);
        }

        .tm-alert-link {
            color: #1D4ED8;
            text-decoration: none;
            font-weight: 500;
        }

        .tm-alert-link:hover {
            text-decoration: underline;
        }

        .tm-profile-grid {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 0.9rem;
            margin-top: 0.5rem;
        }

        @media (max-width: 768px) {
            .tm-profile-grid {
                grid-template-columns: 1fr;
            }
        }

        .tm-profile-stat {
            background-color: var(--tm-surface);
            border: 1px solid var(--tm-outline-variant);
            border-radius: 6px;
            padding: 0.9rem 1.05rem;
            min-width: 0;
        }

        .tm-profile-label {
            font-size: 0.72rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: var(--tm-ink-muted);
            margin-bottom: 0.35rem;
        }

        .tm-profile-value {
            font-family: 'Inter', sans-serif;
            font-size: 1.25rem;
            font-weight: 600;
            color: var(--tm-ink);
            line-height: 1.3;
            overflow-wrap: anywhere;
            word-break: break-word;
        }

        .tm-profile-value.tm-mono-num {
            font-family: 'Source Code Pro', monospace;
        }

        .tm-profile-sub {
            font-size: 0.78rem;
            color: var(--tm-ink-muted);
            margin-top: 0.25rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


SIDEBAR_NAV_ITEMS: list[tuple[str, str]] = [
    ("Dashboard", ":material/dashboard:"),
    ("Tenders", ":material/description:"),
    ("Eligibility Report", ":material/fact_check:"),
    ("Matches", ":material/verified:"),
    ("Proposal & Approval", ":material/edit_document:"),
    ("Applications", ":material/track_changes:"),
]


def render_sidebar_brand(company: dict[str, Any], qualifying_count: int = 0) -> None:
    """Render the Stitch Procurement Desk brand header in the sidebar."""
    st.sidebar.markdown(
        """
        <div style="padding: 0.1rem 0.85rem 1.05rem 0.85rem; border-bottom: 1px solid #23304D; margin-bottom: 0.95rem;">
            <div style="font-family: 'Source Serif 4', Georgia, serif; font-size: 1.75rem; font-weight: 700; color: #FFFFFF; line-height: 1.15; letter-spacing: -0.015em; text-align: left;">
                TenderMind
            </div>
            <div style="font-family: 'Source Code Pro', monospace; font-size: 0.72rem; font-weight: 500; color: #9EABCE; text-transform: uppercase; letter-spacing: 0.14em; margin-top: 0.3rem; text-align: left;">
                PROCUREMENT DESK
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar_footer(company: dict[str, Any]) -> None:
    """Legacy no-op retained for compatibility; sidebar footer removed per UI spec."""
    return None


def render_sidebar(company: dict[str, Any], active_view: str) -> str | None:
    """Render the unified TenderMind sidebar and return the clicked view name, if any."""
    render_sidebar_brand(company)

    clicked_view: str | None = None
    for label, icon in SIDEBAR_NAV_ITEMS:
        is_active = active_view == label
        if st.sidebar.button(
            label,
            icon=icon,
            key=f"tm_nav_{label}",
            use_container_width=True,
            type="primary" if is_active else "secondary",
        ):
            clicked_view = label

    st.sidebar.markdown(
        '<div style="border-top: 1px solid #23304D; margin: 1.25rem 0 0.85rem 0;"></div>',
        unsafe_allow_html=True,
    )

    with st.sidebar.container(key="tm_sidebar_profile"):
        is_profile = active_view == "Company Profile"
        if st.button(
            "Company Profile",
            icon=":material/account_circle:",
            key="tm_nav_Company Profile",
            use_container_width=True,
            type="primary" if is_profile else "secondary",
        ):
            clicked_view = "Company Profile"

    return clicked_view


def render_page_header(title: str, subtitle: str, right_badge: str = "") -> None:
    """Render the Stitch editorial page header."""
    badge_html = (
        f'<div class="tm-mono" style="color: #45464D; background: #F2F1EC; padding: 0.35rem 0.7rem; border-radius: 4px; border: 1px solid #E4E2DD;">{html.escape(right_badge)}</div>'
        if right_badge
        else ""
    )
    st.markdown(
        f"""
        <div class="tm-header">
            <div>
                <h1 class="tm-title">{html.escape(title)}</h1>
                <div class="tm-subtitle">{html.escape(subtitle)}</div>
            </div>
            {badge_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def status_badge_html(status: str) -> str:
    """Return an HTML pill badge matching Stitch status tokens."""
    bg, fg, _ = STATUS_STYLES.get(status, ("#F4F4F5", "#52525B", "#27272A"))
    safe = html.escape(status)
    return f'<span class="tm-badge" style="background-color: {bg}; color: {fg}; border: 1px solid {fg}22;">{safe}</span>'


def segmented_bar_html(report: list[dict[str, Any]]) -> str:
    """Return a Stitch 4-segment horizontal bar for requirement statuses."""
    total = len(report)
    if total == 0:
        return '<div class="tm-seg-bar"></div>'

    counts = {
        "Satisfied": sum(1 for r in report if r.get("status") == "Satisfied"),
        "Not satisfied": sum(1 for r in report if r.get("status") == "Not satisfied"),
        "Needs verification": sum(1 for r in report if r.get("status") == "Needs verification"),
        "Missing": sum(1 for r in report if r.get("status") == "Missing"),
    }
    colors = {
        "Satisfied": "#15803D",
        "Not satisfied": "#DC2626",
        "Needs verification": "#D97706",
        "Missing": "#A1A1AA",
    }
    segments = []
    for key in ("Satisfied", "Not satisfied", "Needs verification", "Missing"):
        if counts[key] > 0:
            pct = (counts[key] / total) * 100
            segments.append(
                f'<div style="width: {pct:.2f}%; background-color: {colors[key]};" title="{key}: {counts[key]}"></div>'
            )
    return f'<div class="tm-seg-bar">{"".join(segments)}</div>'


ALERT_META: dict[str, tuple[str, str, str]] = {
    "new_tender": ("New Tender", "#EFF6FF", "#1D4ED8"),
    "tn_public_update": ("Portal Update", "#ECFDF5", "#15803D"),
    "page_changed": ("Page Changed", "#FFFBEB", "#B45309"),
    "tn_check_manual": ("Manual Check", "#FFFBEB", "#B45309"),
    "load_failed": ("Load Failed", "#FEF2F2", "#B91C1C"),
    "discovery_error": ("Discovery Error", "#FEF2F2", "#B91C1C"),
}


def _clean_alert_text(raw: str, url: str = "") -> str:
    """Strip HTML tags, entities, and redundant prefixes from alert messages."""
    text = html.unescape(re.sub(r"<[^>]+>", "", raw or "")).strip()
    if text.lower().startswith("new tender found:"):
        text = text[len("new tender found:"):].strip()
    if not text or (url and text == url) or text.startswith(("http://", "https://")):
        parsed = urlparse(url or text)
        tail = parsed.path.rstrip("/").split("/")[-1] if parsed.path else ""
        return tail or parsed.netloc or "New tender notice"
    return text


def _format_alert_timestamp(ts: str) -> str:
    """Format an ISO timestamp into a concise human-readable label."""
    if not ts:
        return ""
    try:
        dt = datetime.fromisoformat(ts)
        return dt.strftime("%d %b %Y, %I:%M %p")
    except ValueError:
        return ts[:16]


def _is_pdf_url(url: str) -> bool:
    """Return True if the URL appears to point directly to a PDF document."""
    if not url:
        return False
    parsed = urlparse(url)
    path_lower = parsed.path.lower()
    query_lower = parsed.query.lower()
    return path_lower.endswith(".pdf") or ".pdf" in query_lower


def clean_tender_title(raw: str, url: str = "") -> str:
    """Strip HTML tags, entities, and redundant prefixes from tender titles/messages."""
    text = html.unescape(re.sub(r"<[^>]+>", "", raw or "")).strip()
    if text.lower().startswith("new tender found:"):
        text = text[len("new tender found:"):].strip()
    if not text or (url and text == url) or text.startswith(("http://", "https://")):
        parsed = urlparse(url or text)
        tail = parsed.path.rstrip("/").split("/")[-1] if parsed.path else ""
        return tail or parsed.netloc or "New tender notice"
    return text


def tender_links_html(url: str, pdf_url: str = "", site_url: str = "") -> str:
    """Return clickable Site and PDF Doc links for a tender URL."""
    url = str(url or "").strip()
    explicit_site = str(site_url or "").strip()
    explicit_pdf = str(pdf_url or "").strip()
    url_is_pdf = _is_pdf_url(url)

    if explicit_site:
        resolved_site = explicit_site
    elif url and not url_is_pdf:
        resolved_site = url
    elif url:
        parsed = urlparse(url)
        resolved_site = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
    else:
        resolved_site = ""

    resolved_pdf = explicit_pdf or (url if url_is_pdf else "")

    domain_source = resolved_site or resolved_pdf or url
    domain = urlparse(domain_source).netloc.replace("www.", "") if domain_source else ""

    meta_parts: list[str] = []
    if domain:
        meta_parts.append(f"<span>{html.escape(domain)}</span>")
    if resolved_site:
        safe_site = html.escape(resolved_site, quote=True)
        meta_parts.append(
            f'<a class="tm-alert-link" href="{safe_site}" target="_blank" rel="noopener noreferrer">Site &#8599;</a>'
        )
    if resolved_pdf:
        safe_pdf = html.escape(resolved_pdf, quote=True)
        meta_parts.append(
            f'<a class="tm-alert-link" href="{safe_pdf}" target="_blank" rel="noopener noreferrer">PDF Doc &#8599;</a>'
        )

    if not meta_parts:
        return ""
    return f'<div class="tm-alert-meta">{"<span>&middot;</span>".join(meta_parts)}</div>'


def alert_card_html(alert: dict[str, Any]) -> str:
    """Render a clean Stitch-styled alert card with both site and PDF doc links."""
    atype = str(alert.get("type", "info"))
    label, bg, fg = ALERT_META.get(atype, ("Notice", "#F4F4F5", "#52525B"))
    url = str(alert.get("url", "") or "").strip()
    title = clean_tender_title(str(alert.get("message", "")), url=url)
    ts_str = _format_alert_timestamp(str(alert.get("timestamp", "")))

    meta_html = tender_links_html(
        url,
        pdf_url=str(alert.get("pdf_url", "") or ""),
        site_url=str(alert.get("site_url", "") or ""),
    )

    time_html = f'<span class="tm-alert-time">{html.escape(ts_str)}</span>' if ts_str else ""

    return (
        f'<div class="tm-alert-card" style="border-left-color: {fg};">'
        f'<div class="tm-alert-top">'
        f'<div class="tm-alert-main">'
        f'<span class="tm-badge" style="background-color: {bg}; color: {fg}; border: 1px solid {fg}22;">{html.escape(label)}</span>'
        f'<span class="tm-alert-title">{html.escape(title)}</span>'
        f'</div>'
        f'{time_html}'
        f'</div>'
        f'{meta_html}'
        f'</div>'
    )


def _format_inr(amount: int | float) -> tuple[str, str]:
    """Format an INR amount with Indian grouping and a Lakh/Crore helper label."""
    val = int(amount or 0)
    s = str(abs(val))
    if len(s) > 3:
        last3 = s[-3:]
        rest = s[:-3]
        groups = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        formatted = ",".join(reversed(groups)) + "," + last3
    else:
        formatted = s
    prefix = "-₹" if val < 0 else "₹"
    main = f"{prefix}{formatted}"

    if val >= 10_000_000:
        sub = f"{val / 10_000_000:.2f} Crore"
    elif val >= 100_000:
        sub = f"{val / 100_000:.2f} Lakh"
    else:
        sub = "Annual revenue"
    return main, sub


def company_profile_stats_html(company: dict[str, Any]) -> str:
    """Render clean, untruncated Company Profile summary cards."""
    turnover_main, turnover_sub = _format_inr(company.get("turnover", 0) or 0)
    exp_years = int(company.get("experience_years", 0) or 0)
    exp_label = f"{exp_years} year" if exp_years == 1 else f"{exp_years} years"
    sector = str(company.get("business", "") or "Not set").strip().title()
    state = str(company.get("state", "") or "").strip()
    sector_sub = f"Operating in {state}" if state else "Primary business domain"

    return (
        '<div class="tm-profile-grid">'
        '<div class="tm-profile-stat">'
        '<div class="tm-profile-label">Annual Turnover</div>'
        f'<div class="tm-profile-value tm-mono-num">{html.escape(turnover_main)}</div>'
        f'<div class="tm-profile-sub">{html.escape(turnover_sub)}</div>'
        '</div>'
        '<div class="tm-profile-stat">'
        '<div class="tm-profile-label">Experience</div>'
        f'<div class="tm-profile-value tm-mono-num">{html.escape(exp_label)}</div>'
        '<div class="tm-profile-sub">Years in operation</div>'
        '</div>'
        '<div class="tm-profile-stat">'
        '<div class="tm-profile-label">Primary Sector</div>'
        f'<div class="tm-profile-value">{html.escape(sector)}</div>'
        f'<div class="tm-profile-sub">{html.escape(sector_sub)}</div>'
        '</div>'
        '</div>'
    )
