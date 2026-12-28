"""TenderMind Streamlit application styled after the Stitch Procurement Desk design."""

from __future__ import annotations

import html
from datetime import date
from typing import Any

import streamlit as st

from draft import generate_draft_and_checklist
from extract import extract_requirements
from match import match_requirements, score_report
from storage import load_json, now_ist_iso, upsert_result
from ui import (
    inject_stitch_theme,
    render_page_header,
    render_sidebar_brand,
    render_sidebar_footer,
    segmented_bar_html,
    status_badge_html,
)

st.set_page_config(page_title="TenderMind — Procurement Desk", layout="wide")


def _render_dashboard(
    company: dict[str, Any],
    seen: dict[str, str],
    results: list[dict[str, Any]],
    watchlist: list[dict[str, str]],
    alerts: list[dict[str, Any]],
    qualifying_count: int,
) -> None:
    company_name = company.get("name", "your company")
    render_page_header(
        "Dashboard",
        f"Daily procurement desk for {company_name}.",
        right_badge=f"{len(watchlist)} watched",
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Discovered", len(seen))
    c2.metric("Analysed", len(results))
    c3.metric("Qualifying (≥85%)", qualifying_count)
    c4.metric("Chosen / Watched", len(watchlist))

    st.markdown('<div class="tm-section-title">Needs your attention</div>', unsafe_allow_html=True)
    if alerts:
        for alert in reversed(alerts):
            atype = alert.get("type", "info")
            msg = alert.get("message", "")
            ts = alert.get("timestamp", "")
            url = alert.get("url", "")
            label = f"[{atype}] {msg}"
            if url:
                label += f" — {url}"
            if ts:
                label += f" ({ts})"
            if atype in ("load_failed", "discovery_error"):
                st.error(label)
            elif atype == "page_changed":
                st.warning(label)
            else:
                st.info(label)
    else:
        with st.container(border=True):
            st.write("No active alerts right now.")
            st.caption("Run `python worker.py` in `tendermind/` to discover new tenders and monitor watched pages.")

    st.markdown('<div class="tm-section-title">Chosen tenders</div>', unsafe_allow_html=True)
    if watchlist:
        results_by_url = {r.get("url"): r for r in results}
        for item in watchlist:
            url = item.get("url", "")
            title = item.get("title", url)
            matched = results_by_url.get(url)
            with st.container(border=True):
                col_left, col_right = st.columns([4, 1])
                with col_left:
                    st.markdown(f"**{title}**")
                    st.caption(url)
                with col_right:
                    if matched:
                        summary = score_report(matched.get("report", []))
                        st.markdown(f"**{summary['score']}%** match")
                        if matched.get("approved_by"):
                            st.caption(f"Approved by {matched['approved_by']}")
                    else:
                        st.caption("Pending analysis")
    else:
        with st.container(border=True):
            st.write("No tenders selected for application yet.")
            st.caption("Open **Matches** from the sidebar to tick qualifying tenders you want to apply for.")


def _render_tenders(
    company: dict[str, Any],
    seen: dict[str, str],
    results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    render_page_header(
        "Tenders",
        "Upload a tender PDF for clause extraction, or pick from discovered links.",
        right_badge=f"{len(seen)} discovered",
    )

    with st.container(border=True):
        st.markdown('<div class="tm-section-title">Upload tender PDF</div>', unsafe_allow_html=True)
        seen_options = ["(Enter custom URL)"] + list(seen.keys())
        selected_seen = st.selectbox(
            "Pick a discovered tender or enter a custom link",
            options=seen_options,
            format_func=lambda u: f"{seen[u]} ({u})" if u in seen else u,
        )

        default_url = "" if selected_seen == "(Enter custom URL)" else selected_seen
        default_title = seen.get(selected_seen, "")

        col_url, col_title = st.columns(2)
        with col_url:
            tender_url = st.text_input("Tender URL", value=default_url)
        with col_title:
            tender_title = st.text_input("Tender Title", value=default_title)

        uploaded_pdf = st.file_uploader("Upload Tender PDF (selectable text)", type=["pdf"])

        if st.button("Extract & Match Requirements", type="primary"):
            if not tender_url.strip():
                st.error("Please enter a tender URL.")
            elif uploaded_pdf is None:
                st.error("Please upload a PDF file.")
            else:
                try:
                    with st.spinner("Extracting requirements and matching against company profile..."):
                        reqs = extract_requirements(uploaded_pdf.read())
                        report = match_requirements(reqs, company)
                        entry = {
                            "url": tender_url.strip(),
                            "title": tender_title.strip() or tender_url.strip(),
                            "report": report,
                            "checklist": [],
                            "draft": "",
                            "approved_by": None,
                            "approved_at": None,
                        }
                        results = upsert_result(entry)
                    st.success(f"Extracted and evaluated {len(report)} requirements. View details in Eligibility Report.")
                except Exception as exc:
                    st.error(f"Could not process PDF: {exc}")

    st.markdown('<div class="tm-section-title">Discovered tenders</div>', unsafe_allow_html=True)
    analyzed_urls = {r.get("url") for r in results}
    if seen:
        for url, title in seen.items():
            is_done = url in analyzed_urls
            badge = (
                status_badge_html("Satisfied").replace("Satisfied", "Analysed")
                if is_done
                else status_badge_html("Missing").replace("Missing", "Not yet analysed")
            )
            st.markdown(
                f"""
                <div class="tm-card" style="display:flex; justify-content:space-between; align-items:center; gap:1rem;">
                    <div>
                        <div style="font-weight:600; color:#14213D;">{html.escape(title)}</div>
                        <div class="tm-mono" style="color:#45464D; margin-top:0.2rem;">{html.escape(url)}</div>
                    </div>
                    <div>{badge}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
    else:
        with st.container(border=True):
            st.caption("No discovered links recorded yet in `data/seen.json`.")

    return results


def _render_eligibility_report(results: list[dict[str, Any]]) -> None:
    render_page_header(
        "Eligibility Report",
        "Requirement-by-requirement evaluation and exact tender clause verification.",
        right_badge=f"{len(results)} analysed",
    )

    if not results:
        with st.container(border=True):
            st.info("No tenders analyzed yet. Upload a PDF on the **Tenders** page first.")
        return

    titles = [f"{r.get('title', r.get('url'))} ({r.get('url')})" for r in results]
    chosen_idx = st.selectbox(
        "Select an analysed tender",
        range(len(results)),
        format_func=lambda i: titles[i],
    )
    tender = results[chosen_idx]
    report = tender.get("report", [])
    summary = score_report(report)

    c1, c2, c3 = st.columns(3)
    c1.metric("Match Score", f"{summary['score']}%")
    c2.metric("Satisfied", f"{summary['satisfied']} / {summary['total']}")
    c3.metric("Listing Status", "Listed (≥85%)" if summary["listed"] else "Not listed")

    st.markdown(segmented_bar_html(report), unsafe_allow_html=True)

    if summary["mandatory_failed"]:
        st.error("One or more mandatory requirements are Not satisfied. This tender is excluded from Matches.")
    elif summary["mandatory_warning"]:
        st.warning("One or more mandatory requirements are Missing or Need verification.")

    st.markdown('<div class="tm-section-title">Eligibility requirements</div>', unsafe_allow_html=True)
    for idx, req in enumerate(report, start=1):
        status = req.get("status", "Needs verification")
        verified = req.get("verified", False)
        verified_label = "Verified on page" if verified else "Unverified clause"
        mandatory_label = "Mandatory" if req.get("mandatory") else "Optional"
        req_type = str(req.get("type", "other")).replace("_", " ").title()
        page_num = req.get("page", "?")

        with st.container(border=True):
            st.markdown(
                f"""
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem; margin-bottom:0.5rem;">
                    <div style="font-weight:600; color:#14213D;">
                        #{idx} · {html.escape(req_type)}
                        <span class="tm-mono" style="color:#45464D; font-weight:500; margin-left:0.5rem;">Page {html.escape(str(page_num))} · {mandatory_label}</span>
                    </div>
                    <div>{status_badge_html(status)}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.markdown(f"**Exact tender clause:** {req.get('text', '')}")
            st.caption(f"Extracted value: {req.get('value')} · Clause check: {verified_label}")


def _render_proposal_approval(
    company: dict[str, Any],
    results: list[dict[str, Any]],
) -> None:
    render_page_header(
        "Proposal & Approval",
        "Generate a grounded document checklist and cover letter draft, then record internal approval.",
    )

    if not results:
        with st.container(border=True):
            st.info("Analyse a tender first on the **Tenders** page.")
        return

    titles = [f"{r.get('title', r.get('url'))}" for r in results]
    prop_idx = st.selectbox(
        "Select tender for proposal drafting",
        range(len(results)),
        format_func=lambda i: titles[i],
        key="proposal_select",
    )
    selected_tender = results[prop_idx]

    if st.button("Generate Draft & Checklist", type="primary"):
        try:
            with st.spinner("Generating grounded checklist and proposal..."):
                generated = generate_draft_and_checklist(selected_tender, company)
                selected_tender["checklist"] = generated["checklist"]
                selected_tender["draft"] = generated["draft"]
                selected_tender["approved_by"] = None
                selected_tender["approved_at"] = None
                upsert_result(selected_tender)
            st.success("Draft and checklist saved. Previous approval cleared for review.")
        except Exception as exc:
            st.error(f"Could not generate draft: {exc}")

    col_check, col_draft = st.columns([1, 2])
    with col_check:
        with st.container(border=True):
            st.markdown('<div class="tm-section-title">Document checklist</div>', unsafe_allow_html=True)
            checklist = selected_tender.get("checklist", [])
            if checklist:
                for item in checklist:
                    st.write(f"- [ ] {item}")
            else:
                st.caption("Click **Generate Draft & Checklist** to build the submission checklist.")

    with col_draft:
        with st.container(border=True):
            st.markdown('<div class="tm-section-title">Technical cover letter draft</div>', unsafe_allow_html=True)
            if selected_tender.get("draft"):
                st.markdown(selected_tender["draft"])
            else:
                st.caption("No proposal draft generated yet.")

    with st.container(border=True):
        st.markdown('<div class="tm-section-title">Internal approval</div>', unsafe_allow_html=True)
        if selected_tender.get("approved_by"):
            st.success(
                f"Approved by **{selected_tender['approved_by']}** at `{selected_tender['approved_at']}`"
            )

        approver = st.text_input("Approver Name", value=selected_tender.get("approved_by") or "")
        if st.button("Approve Draft"):
            if not approver.strip():
                st.error("Please enter your name to approve.")
            elif not selected_tender.get("draft"):
                st.error("Generate a draft before approving.")
            else:
                selected_tender["approved_by"] = approver.strip()
                selected_tender["approved_at"] = now_ist_iso()
                upsert_result(selected_tender)
                st.success(
                    f"Recorded approval by {selected_tender['approved_by']} at {selected_tender['approved_at']}"
                )


def _render_company_profile(company: dict[str, Any]) -> None:
    render_page_header(
        "Company Profile",
        "Company records used by the matching engine and proposal drafter.",
        right_badge=company.get("state", "Not set"),
    )

    with st.container(border=True):
        st.markdown(f'<div class="tm-section-title">{html.escape(str(company.get("name", "Not configured")))}</div>', unsafe_allow_html=True)
        c1, c2, c3 = st.columns(3)
        c1.metric("Annual Turnover", f"₹{company.get('turnover', 0):,}")
        c2.metric("Experience", f"{company.get('experience_years', 0)} years")
        c3.metric("Primary Sector", str(company.get("business", "Not set")).title())

    col_certs, col_proj = st.columns(2)
    with col_certs:
        with st.container(border=True):
            st.markdown('<div class="tm-section-title">Certificates & registrations</div>', unsafe_allow_html=True)
            certs = company.get("certificates", [])
            today_str = date.today().isoformat()
            if certs:
                for cert in certs:
                    cname = cert.get("name", "Unnamed")
                    expires = cert.get("expires", "")
                    is_valid = bool(expires and expires >= today_str)
                    badge = (
                        status_badge_html("Satisfied").replace("Satisfied", f"Valid · {expires}")
                        if is_valid
                        else status_badge_html("Not satisfied").replace("Not satisfied", f"Expired · {expires or 'N/A'}")
                    )
                    st.markdown(
                        f'<div style="display:flex; justify-content:space-between; align-items:center; padding:0.45rem 0; border-bottom:1px solid #E4E2DD;">'
                        f'<span style="font-weight:500;">{html.escape(cname)}</span>{badge}</div>',
                        unsafe_allow_html=True,
                    )
            else:
                st.caption("No certificates configured in `data/company.json`.")

    with col_proj:
        with st.container(border=True):
            st.markdown('<div class="tm-section-title">Past projects</div>', unsafe_allow_html=True)
            projects = company.get("past_projects", [])
            if projects:
                for proj in projects:
                    st.write(f"- {proj}")
            else:
                st.caption("No past projects recorded in `data/company.json`.")


def main() -> None:
    inject_stitch_theme()

    company = load_json("company.json", {})
    seen: dict[str, str] = load_json("seen.json", {})
    results: list[dict[str, Any]] = load_json("results.json", [])
    watchlist: list[dict[str, str]] = load_json("watchlist.json", [])
    alerts: list[dict[str, Any]] = load_json("alerts.json", [])

    qualifying_count = sum(1 for r in results if score_report(r.get("report", []))["listed"])

    render_sidebar_brand(company, qualifying_count)
    view = st.sidebar.radio(
        "Workspace",
        [
            "Dashboard",
            "Tenders",
            "Eligibility Report",
            "Proposal & Approval",
            "Company Profile",
        ],
        label_visibility="collapsed",
    )
    render_sidebar_footer(company)

    if view == "Dashboard":
        _render_dashboard(company, seen, results, watchlist, alerts, qualifying_count)
    elif view == "Tenders":
        _render_tenders(company, seen, results)
    elif view == "Eligibility Report":
        _render_eligibility_report(results)
    elif view == "Proposal & Approval":
        _render_proposal_approval(company, results)
    elif view == "Company Profile":
        _render_company_profile(company)


if __name__ == "__main__":
    main()
