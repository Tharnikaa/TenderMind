"""Matching Tenders page: lists qualifying tenders (>=85%, no mandatory failures) and saves watchlist."""

from __future__ import annotations

from typing import Any

import streamlit as st

from match import score_report
from storage import load_json, save_json
from ui import (
    inject_stitch_theme,
    render_page_header,
    render_sidebar_brand,
    render_sidebar_footer,
    segmented_bar_html,
)

st.set_page_config(page_title="Matches — TenderMind", layout="wide")
inject_stitch_theme()

company = load_json("company.json", {})
results: list[dict[str, Any]] = load_json("results.json", [])
watchlist: list[dict[str, str]] = load_json("watchlist.json", [])
watched_urls = {item.get("url") for item in watchlist if item.get("url")}

qualifying: list[tuple[dict[str, Any], dict[str, Any]]] = []
excluded: list[tuple[dict[str, Any], dict[str, Any]]] = []

for tender in results:
    summary = score_report(tender.get("report", []))
    if summary["listed"]:
        qualifying.append((tender, summary))
    else:
        excluded.append((tender, summary))

render_sidebar_brand(company, len(qualifying))
render_sidebar_footer(company)

render_page_header(
    "Matches",
    "Tenders scoring 85% or higher with zero failed mandatory requirements.",
    right_badge=f"{len(qualifying)} qualifying",
)

if not results:
    with st.container(border=True):
        st.info("No tenders analyzed yet. Upload a tender PDF on the **Tenders** view first.")
else:
    if not qualifying:
        with st.container(border=True):
            st.markdown('<div class="tm-section-title">No qualifying matches yet</div>', unsafe_allow_html=True)
            st.write("No tenders currently meet the ≥85% threshold with zero failed mandatory requirements.")
    else:
        updated_watchlist: list[dict[str, str]] = []
        for idx, (tender, summary) in enumerate(qualifying):
            url = tender.get("url", "")
            title = tender.get("title", url)
            report = tender.get("report", [])
            with st.container(border=True):
                col_info, col_check = st.columns([4, 1])
                with col_info:
                    st.markdown(f"### {title}")
                    st.caption(url)
                    st.write(
                        f"**Score:** {summary['score']}% ({summary['satisfied']}/{summary['total']} satisfied)"
                    )
                    st.markdown(segmented_bar_html(report), unsafe_allow_html=True)
                    if summary["mandatory_warning"]:
                        st.warning("Warning: at least one mandatory requirement is Missing or Needs verification.")
                with col_check:
                    ticked = st.checkbox(
                        "I want to apply",
                        value=url in watched_urls,
                        key=f"watch_{idx}_{url}",
                    )
                    if ticked and url:
                        updated_watchlist.append({"url": url, "title": title})

        # Keep any watched URLs not currently in results.json, plus ticked qualifying ones
        qualifying_urls = {t.get("url") for t, _ in qualifying}
        for item in watchlist:
            if item.get("url") not in qualifying_urls:
                updated_watchlist.append(item)

        if updated_watchlist != watchlist:
            save_json("watchlist.json", updated_watchlist)
            st.toast("Watchlist saved.")

    if excluded:
        with st.expander(f"Excluded / Not Listed Tenders ({len(excluded)})"):
            for tender, summary in excluded:
                reasons = []
                if summary["score"] < 85.0:
                    reasons.append(f"Score {summary['score']}% < 85%")
                if summary["mandatory_failed"]:
                    reasons.append("Mandatory requirement Not satisfied")
                st.write(f"- **{tender.get('title', tender.get('url'))}**: {', '.join(reasons)}")
