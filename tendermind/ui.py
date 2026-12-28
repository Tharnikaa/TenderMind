"""Shared Stitch-based UI theme and HTML components for TenderMind."""

from __future__ import annotations

import html
from typing import Any

import streamlit as st

STATUS_STYLES: dict[str, tuple[str, str, str]] = {
    "Satisfied": ("#ECFDF5", "#15803D", "#14532D"),
    "Not satisfied": ("#FEF2F2", "#B91C1C", "#7F1D1D"),
    "Missing": ("#F4F4F5", "#52525B", "#27272A"),
    "Needs verification": ("#FFFBEB", "#B45309", "#78350F"),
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

        section[data-testid="stSidebar"] * {
            color: #F7F5F0;
        }

        section[data-testid="stSidebar"] .stRadio label {
            padding: 0.45rem 0.65rem;
            border-radius: 6px;
            transition: background-color 120ms ease-out;
        }

        section[data-testid="stSidebar"] .stRadio label:hover {
            background-color: rgba(35, 48, 77, 0.7);
        }

        section[data-testid="stSidebar"] [data-testid="stSidebarNav"] a {
            border-radius: 6px;
            color: var(--tm-sidebar-muted);
        }

        section[data-testid="stSidebar"] [data-testid="stSidebarNav"] a:hover {
            background-color: rgba(35, 48, 77, 0.7);
            color: #F7F5F0;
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
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar_brand(company: dict[str, Any], qualifying_count: int) -> None:
    """Render the Stitch Procurement Desk brand header and company footer in the sidebar."""
    st.sidebar.markdown(
        """
        <div style="padding: 0.25rem 0 1rem 0; border-bottom: 1px solid #23304D; margin-bottom: 1rem;">
            <div style="font-family: 'Source Serif 4', Georgia, serif; font-size: 1.4rem; font-weight: 600; color: #F7F5F0; line-height: 1.2;">
                TenderMind
            </div>
            <div style="font-family: 'Source Code Pro', monospace; font-size: 0.72rem; color: #9EABCE; text-transform: uppercase; letter-spacing: 0.08em; margin-top: 0.2rem;">
                Procurement Desk
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if qualifying_count > 0:
        st.sidebar.markdown(
            f"""
            <div style="background: #23304D; border-radius: 6px; padding: 0.5rem 0.75rem; margin-bottom: 0.75rem; display: flex; justify-content: space-between; align-items: center;">
                <span style="font-size: 0.82rem; color: #F7F5F0;">Qualifying Matches</span>
                <span style="background: #D97706; color: #14213D; font-family: 'Source Code Pro', monospace; font-size: 0.75rem; font-weight: 700; padding: 0.1rem 0.45rem; border-radius: 4px;">{qualifying_count}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_sidebar_footer(company: dict[str, Any]) -> None:
    """Render company identity at the bottom of the sidebar."""
    name = html.escape(str(company.get("name", "Not configured")))
    state = html.escape(str(company.get("state", "State not set")))
    turnover = company.get("turnover", 0) or 0
    st.sidebar.markdown(
        f"""
        <div style="border-top: 1px solid #23304D; padding-top: 0.9rem; margin-top: 1.5rem;">
            <div style="font-size: 0.82rem; font-weight: 600; color: #F7F5F0;">{name}</div>
            <div style="font-family: 'Source Code Pro', monospace; font-size: 0.72rem; color: #9EABCE; margin-top: 0.2rem;">
                {state} · ₹{turnover:,}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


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
