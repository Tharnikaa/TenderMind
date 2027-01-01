"""TenderMind Streamlit application styled after the Stitch Procurement Desk design."""

from __future__ import annotations

import html
import re
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import streamlit as st

from company_profile import (
    BUSINESS_CATEGORY_OPTIONS,
    BUSINESS_CONSTITUTION_OPTIONS,
    COMPLIANCE_DOCUMENT_ITEMS,
    PAT_YEARS,
    PROJECT_CATEGORY_OPTIONS,
    PROJECT_STATUS_OPTIONS,
    add_current_project,
    add_previous_project,
    attach_compliance_document,
    get_compliance_completion_counts,
    normalize_company_profile,
    persist_company_profile,
    remove_current_project,
    remove_previous_project,
    save_profile_pdf_to_vault,
)
from draft import generate_draft_and_checklist
from extract import extract_deadline_from_pdf, extract_requirements_with_stats
from form_assistant import (
    FORM_SECTIONS,
    analyze_application_form,
    approve_form_session,
    create_form_session,
    export_entry_sheet_csv,
    export_entry_sheet_markdown,
    extract_company_document_facts,
    generate_field_draft_response,
    map_fields_to_company,
    populate_fillable_pdf,
    save_user_value_to_company_profile,
    update_form_session_fields,
    validate_form_fields,
)
from match import match_requirements, score_report
from storage import (
    append_alert,
    get_application_by_url,
    get_documents_dir,
    get_form_session_by_url,
    load_applications,
    load_documents,
    load_json,
    now_ist_iso,
    save_json,
    upsert_document,
    upsert_result,
)
from tntenders import (
    APPLICATION_STATUSES,
    apply_public_check_result,
    can_run_manual_check,
    check_public_tender_status,
    create_or_sync_from_approval,
    is_tntenders_url,
    record_application_status_update,
)
from ui import (
    alert_card_html,
    clean_tender_title,
    company_profile_stats_html,
    inject_stitch_theme,
    render_page_header,
    render_sidebar,
    segmented_bar_html,
    status_badge_html,
    tender_links_html,
)

st.set_page_config(page_title="TenderMind — Procurement Desk", layout="wide")


def _render_dashboard(
    company: dict[str, Any],
    seen: dict[str, str],
    results: list[dict[str, Any]],
    watchlist: list[dict[str, str]],
    alerts: list[dict[str, Any]],
    qualifying_count: int,
    applications_count: int,
) -> None:
    company_name = company.get("name", "your company")
    render_page_header(
        "Dashboard",
        f"Daily procurement desk for {company_name}.",
        right_badge=f"{len(watchlist)} watched",
    )

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Discovered", len(seen))
    c2.metric("Analysed", len(results))
    c3.metric("Qualifying (≥75%)", qualifying_count)
    c4.metric("Chosen / Watched", len(watchlist))
    c5.metric("Tracked Apps", applications_count)

    st.markdown('<div class="tm-section-title">Needs your attention</div>', unsafe_allow_html=True)
    if alerts:
        ordered_alerts = list(reversed(alerts))
        visible_limit = 5
        show_all = st.session_state.get("tm_show_all_alerts", False)
        displayed = ordered_alerts if show_all else ordered_alerts[:visible_limit]
        for alert in displayed:
            st.markdown(alert_card_html(alert), unsafe_allow_html=True)
        if len(ordered_alerts) > visible_limit:
            toggle_label = (
                "Show fewer"
                if show_all
                else f"Show all alerts ({len(ordered_alerts)})"
            )
            if st.button(toggle_label, key="tm_toggle_alerts"):
                st.session_state["tm_show_all_alerts"] = not show_all
                st.rerun()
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
                        pdf_bytes = uploaded_pdf.read()
                        extraction = extract_requirements_with_stats(pdf_bytes)
                        reqs = extraction["requirements"]
                        deadline = extract_deadline_from_pdf(pdf_bytes)
                        report = match_requirements(reqs, company)
                        entry = {
                            "url": tender_url.strip(),
                            "title": tender_title.strip() or tender_url.strip(),
                            "deadline": deadline,
                            "report": report,
                            "extraction_stats": extraction["stats"],
                            "rejected_requirements": extraction["rejected"],
                            "checklist": [],
                            "draft": "",
                            "approved_by": None,
                            "approved_at": None,
                        }
                        results = upsert_result(entry)
                    st.success(
                        f"Extracted {extraction['stats']['total_unique_requirements']} unique requirements "
                        f"({extraction['stats']['duplicates_merged']} duplicates merged, "
                        f"{extraction['stats']['needs_review']} needing review). View details in Eligibility Report."
                    )
                except Exception as exc:
                    st.error(f"Could not process PDF: {exc}")

    st.markdown('<div class="tm-section-title">Discovered tenders</div>', unsafe_allow_html=True)
    analyzed_urls = {r.get("url") for r in results}
    if seen:
        alerts_by_url = {
            str(a.get("url", "")): a
            for a in load_json("alerts.json", [])
            if a.get("url")
        }
        for url, title in seen.items():
            is_done = url in analyzed_urls
            badge = (
                status_badge_html("Satisfied").replace("Satisfied", "Analysed")
                if is_done
                else status_badge_html("Missing").replace("Missing", "Not yet analysed")
            )
            alert_meta = alerts_by_url.get(url, {})
            clean_title = clean_tender_title(title, url=url)
            links_html = tender_links_html(
                url,
                pdf_url=str(alert_meta.get("pdf_url", "") or ""),
                site_url=str(alert_meta.get("site_url", "") or ""),
            )
            st.markdown(
                f"""
                <div class="tm-card tm-tender-card">
                    <div class="tm-tender-info">
                        <div class="tm-tender-title">{html.escape(clean_title)}</div>
                        <div class="tm-tender-url">{links_html}</div>
                    </div>
                    <div class="tm-tender-status">{badge}</div>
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
    deadline = tender.get("deadline")
    summary = score_report(report, deadline=deadline)

    c1, c2, c3 = st.columns(3)
    c1.metric("Match Score", f"{summary['score']}%")
    c2.metric("Satisfied", f"{summary['satisfied']} / {summary['total']}")
    c3.metric("Listing Status", "Listed (≥75%)" if summary["listed"] else "Not listed")

    ext_stats = tender.get("extraction_stats") or {}
    if ext_stats:
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Unique Requirements", ext_stats.get("total_unique_requirements", len(report)))
        verified_count = sum(1 for r in report if r.get("validation_status") == "verified" or r.get("verified"))
        s2.metric("Verified", verified_count)
        s3.metric("Needs Review", ext_stats.get("needs_review", 0))
        s4.metric("Rejected Candidates", ext_stats.get("rejected_candidates", 0))

    if summary["deadline_passed"]:
        deadline_badge = status_badge_html("Not satisfied").replace(
            "Not satisfied", f"Deadline Passed · {deadline}"
        )
        st.markdown(
            f"""
            <div style="display:flex; align-items:center; gap:0.75rem; padding:0.75rem 1rem; border-radius:0.5rem; background:#FEF2F2; border:1px solid #FECACA; margin:0.5rem 0 0.75rem 0;">
                {deadline_badge}
                <span style="color:#991B1B; font-weight:500;">
                    Eligibility Score: <strong>{summary['score']}%</strong> — The submission deadline ({html.escape(str(deadline))}) has passed.
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown(segmented_bar_html(report), unsafe_allow_html=True)

    if summary["mandatory_failed"]:
        st.error("One or more mandatory requirements are Not satisfied. This tender is excluded from Matches.")
    elif summary["mandatory_warning"]:
        st.warning("One or more mandatory requirements are Missing or Need verification.")

    with st.container(border=True):
        st.markdown('<div class="tm-section-title">Pre-Submission & Deadline Checklist</div>', unsafe_allow_html=True)
        if summary["deadline_passed"]:
            dl_badge = status_badge_html("Not satisfied").replace("Not satisfied", f"Deadline Passed ({deadline})")
        elif deadline:
            dl_badge = status_badge_html("Satisfied").replace("Satisfied", f"Open until {deadline}")
        else:
            dl_badge = status_badge_html("Needs verification").replace("Needs verification", "Deadline not detected")
        score_badge = (
            status_badge_html("Satisfied").replace("Satisfied", f"{summary['score']}% (≥75%)")
            if summary["score"] >= 75.0
            else status_badge_html("Not satisfied").replace("Not satisfied", f"{summary['score']}% (<75%)")
        )
        mand_badge = (
            status_badge_html("Not satisfied").replace("Not satisfied", "Failed")
            if summary["mandatory_failed"]
            else (
                status_badge_html("Needs verification").replace("Needs verification", "Needs review")
                if summary["mandatory_warning"]
                else status_badge_html("Satisfied").replace("Satisfied", "All passed")
            )
        )
        st.markdown(
            f'<div style="display:flex; flex-direction:column; gap:0.45rem;">'
            f'<div style="display:flex; justify-content:space-between; align-items:center;"><span>Submission Deadline</span>{dl_badge}</div>'
            f'<div style="display:flex; justify-content:space-between; align-items:center;"><span>Eligibility Score Threshold (≥75%)</span>{score_badge}</div>'
            f'<div style="display:flex; justify-content:space-between; align-items:center;"><span>Mandatory Requirements</span>{mand_badge}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )

    st.markdown('<div class="tm-section-title">Eligibility requirements</div>', unsafe_allow_html=True)
    for idx, req in enumerate(report, start=1):
        status = req.get("status", "Needs verification")
        verified = req.get("verified", False)
        val_status = req.get("validation_status") or ("verified" if verified else "needs_review")
        verified_label = (
            "Verified on page"
            if val_status == "verified"
            else ("Needs review" if val_status == "needs_review" else "Rejected")
        )
        mandatory_label = "Mandatory" if req.get("mandatory") else "Optional"
        req_id = req.get("requirement_id") or f"#{idx}"
        category = str(req.get("category") or req.get("type") or "other").replace("_", " ").title()
        subcategory = str(req.get("subcategory") or "").replace("_", " ").title()
        cat_label = f"{category} / {subcategory}" if subcategory and subcategory.lower() != category.lower() else category
        pages_list = req.get("pages") or ([req.get("page")] if req.get("page") else ["?"])
        pages_str = ", ".join(str(p) for p in pages_list)

        with st.container(border=True):
            st.markdown(
                f"""
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem; margin-bottom:0.5rem;">
                    <div style="font-weight:600; color:#14213D;">
                        {html.escape(str(req_id))} · {html.escape(cat_label)}
                        <span class="tm-mono" style="color:#45464D; font-weight:500; margin-left:0.5rem;">Pages {html.escape(pages_str)} · {mandatory_label}</span>
                    </div>
                    <div>{status_badge_html(status)}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if req.get("condition"):
                st.markdown(f"**Condition:** {req['condition']}")
            st.markdown(f"**Exact tender clause:** {req.get('text', '')}")
            val_parts = [p for p in (req.get("operator"), req.get("value"), req.get("currency"), req.get("unit")) if p is not None and p != ""]
            val_summary = " ".join(str(p) for p in val_parts) if val_parts else "None"
            period_str = f" · Period: {req['period']}" if req.get("period") else ""
            st.caption(f"Extracted condition: {val_summary}{period_str} · Verification: {verified_label}")
            if req.get("evidence_required"):
                st.caption(f"Evidence required: {', '.join(str(e) for e in req['evidence_required'])}")
            refs = req.get("source_references") or []
            if len(refs) > 1:
                with st.expander(f"All {len(refs)} source references"):
                    for ref in refs:
                        st.markdown(f"- **Page {ref.get('page', '?')}:** {ref.get('text', '')}")

    rejected_reqs = tender.get("rejected_requirements") or []
    if rejected_reqs:
        with st.expander(f"Rejected Extraction Candidates ({len(rejected_reqs)})"):
            for rej in rejected_reqs:
                st.markdown(f"- **Page {rej.get('page', '?')}:** {rej.get('text', '')} — *{'; '.join(rej.get('validation_notes', []))}*")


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

        if selected_tender.get("approved_by"):
            st.markdown("---")
            tender_url = str(selected_tender.get("url", "")).strip()
            existing_app = get_application_by_url(tender_url) if tender_url else None
            is_tn = is_tntenders_url(tender_url)
            if existing_app:
                st.caption(
                    f"Already tracked in Application Tracking — private status: "
                    f"**{existing_app.get('application_status', 'Draft Approved')}**."
                )
                btn_label = "Sync Approval to Tracking"
            else:
                portal_note = (
                    "Eligible for TN eProcurement (`tntenders.gov.in`) hybrid public tracking."
                    if is_tn
                    else "Non-`tntenders.gov.in` URL — will be tracked manually."
                )
                st.caption(portal_note)
                btn_label = "Add to Application Tracking"

            if st.button(btn_label, key=f"track_handoff_{prop_idx}"):
                try:
                    tracked = create_or_sync_from_approval(selected_tender)
                    st.success(
                        f"Tracking active ({tracked.get('application_status', 'Draft Approved')}). "
                        f"Portal: {tracked.get('portal', 'other')}."
                    )
                except Exception as exc:
                    st.error(f"Could not add to application tracking: {exc}")

    if selected_tender.get("draft"):
        _render_form_assistant(selected_tender, company, prop_idx)


def _render_form_assistant(
    selected_tender: dict[str, Any],
    company: dict[str, Any],
    prop_idx: int,
) -> None:
    st.markdown("---")
    st.markdown('<div class="tm-section-title">Application Form Filling Assistant</div>', unsafe_allow_html=True)
    st.caption(
        "Upload a selectable-text tender application form PDF to extract fields, auto-map against "
        "your company profile and Document Vault, validate, approve, and export a copy-ready sheet "
        "for manual entry on the official portal."
    )

    tender_url = str(selected_tender.get("url", "")).strip()
    documents = load_documents()
    session = get_form_session_by_url(tender_url) if tender_url else None

    with st.container(border=True):
        form_pdf = st.file_uploader(
            "Upload Application Form PDF (fillable AcroForm or selectable text)",
            type=["pdf"],
            key=f"form_pdf_uploader_{prop_idx}",
        )
        if st.button("Extract & Auto-Map Form Fields", type="primary", key=f"extract_form_btn_{prop_idx}"):
            if form_pdf is None:
                st.error("Please upload an application form PDF first.")
            else:
                try:
                    with st.spinner("Analysing PDF form and mapping company records..."):
                        raw_bytes = form_pdf.read()
                        analysis = analyze_application_form(raw_bytes)
                        fields = analysis["fields"]
                        if not fields:
                            st.warning("No fillable fields were detected in this PDF.")
                        else:
                            safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", form_pdf.name)
                            orig_path = get_documents_dir() / f"form_{uuid.uuid4().hex[:8]}_{safe_name}"
                            orig_path.write_bytes(raw_bytes)
                            tracked_app = get_application_by_url(tender_url)
                            tender_ctx = {
                                "title": selected_tender.get("title", ""),
                                "url": tender_url,
                                "tender_id": tracked_app.get("tender_id") if tracked_app else None,
                            }
                            mapped = map_fields_to_company(
                                fields,
                                company=company,
                                documents=documents,
                                tender=tender_ctx,
                            )
                            session = create_form_session(
                                selected_tender,
                                mapped,
                                form_filename=form_pdf.name,
                                is_fillable_pdf=analysis["is_fillable_pdf"],
                                source_pdf_path=str(orig_path),
                            )
                            fmt_note = "Fillable AcroForm PDF" if analysis["is_fillable_pdf"] else "Non-fillable PDF (draft export)"
                            st.success(f"Detected **{fmt_note}** — mapped {len(mapped)} form fields.")
                            st.rerun()
                except Exception as exc:
                    st.error(f"Could not extract form fields: {exc}")

    if not session:
        return

    fields = session.get("fields", [])
    validation = validate_form_fields(fields, documents)
    summary = validation["summary"]
    is_fillable = bool(session.get("is_fillable_pdf"))

    st.progress(
        min(1.0, max(0.0, summary.get("completion_pct", 0.0) / 100.0)),
        text=f"Form completion: {summary.get('completion_pct', 0.0)}% ({summary.get('filled', 0)}/{summary['total']} fields populated)",
    )
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Total Fields", summary["total"])
    m2.metric("Auto-Filled", summary["mapped"])
    m3.metric("Needs Review", summary["needs_verification"])
    m4.metric("Info Required", summary["missing"] + summary["expired"])
    m5.metric("Errors", len(validation["errors"]))

    if is_fillable:
        st.info("Native fillable PDF detected — approved values can be written directly into a **separate populated PDF copy**.")
    else:
        st.info("Non-fillable PDF — tender form will be exported as a structured completed draft sheet (`.md` / `.csv`).")

    if validation["errors"]:
        st.error(f"{len(validation['errors'])} validation error(s) must be resolved before final approval.")
        for err in validation["errors"]:
            st.markdown(f"- **{err['label']}**: {err['message']}")
    if validation["warnings"]:
        st.warning(f"{len(validation['warnings'])} warning(s) to review before portal entry.")
        for warn in validation["warnings"]:
            st.markdown(f"- **{warn['label']}**: {warn['message']}")

    doc_options = ["(None)"] + [str(d.get("id", "")) for d in documents]
    doc_labels = {str(d.get("id", "")): f"{d.get('label', 'Doc')} ({d.get('doc_type', '')})" for d in documents}

    sections: dict[str, list[dict[str, Any]]] = {}
    for f in fields:
        sections.setdefault(str(f.get("section", "Tender-Specific Questions")), []).append(f)

    # Render interactive review & per-field controls grouped into canonical 8 sections
    updated_map: dict[str, dict[str, Any]] = {str(f["field_id"]): dict(f) for f in fields}
    tracked_app = get_application_by_url(tender_url)
    tender_ctx = {
        "title": selected_tender.get("title", ""),
        "url": tender_url,
        "tender_id": tracked_app.get("tender_id") if tracked_app else None,
    }

    for sec in FORM_SECTIONS:
        items = sections.get(sec)
        if not items:
            continue
        with st.expander(f"{sec} ({len(items)} fields)", expanded=True):
            if st.button(f"Approve Section: {sec}", key=f"sec_app_{session['id']}_{sec}"):
                for it in items:
                    fid = str(it["field_id"])
                    if str(updated_map[fid].get("value") or "").strip():
                        updated_map[fid]["status"] = "Approved"
                        updated_map[fid]["user_decision"] = "approved"
                update_form_session_fields(session["id"], [updated_map[str(f["field_id"])] for f in fields])
                st.success(f"Approved populated fields in **{sec}**.")
                st.rerun()

            for f in items:
                fid = str(f.get("field_id", ""))
                label = str(f.get("label", fid))
                ftype = str(f.get("field_type", "text"))
                req_mark = " *" if f.get("required") else ""
                status = str(f.get("status", "Information Required"))
                source_ref = str(f.get("source_ref") or f.get("source") or "none")
                conf = str(f.get("confidence") or "Low")

                with st.container(border=True):
                    col_lbl, col_val = st.columns([1.3, 2.0])
                    with col_lbl:
                        st.markdown(
                            f"**{html.escape(label)}{req_mark}**<br/>"
                            f"{status_badge_html(status)} "
                            f'<span class="tm-mono" style="font-size:0.72rem; color:#45464D;">{html.escape(conf)} conf · p.{f.get("page", "?")}</span><br/>'
                            f'<span class="tm-mono" style="font-size:0.72rem; color:#45464D;">Source: {html.escape(source_ref)}</span>',
                            unsafe_allow_html=True,
                        )
                        if f.get("calculation"):
                            st.caption(f"Calculation: `{f['calculation']}`")
                        if f.get("missing_reason"):
                            st.caption(f"Missing: {f['missing_reason']}")
                        if f.get("needed_document"):
                            st.caption(f"Needed: {f['needed_document']}")
                        if f.get("requires_human_approval"):
                            st.caption("Sensitive / declaration — requires human approval.")

                    with col_val:
                        new_f = updated_map[fid]
                        if ftype == "file_upload":
                            curr_doc = str(f.get("attached_doc_id") or "")
                            curr_idx = doc_options.index(curr_doc) if curr_doc in doc_options else 0
                            picked = st.selectbox(
                                f"Attach document for {label}",
                                options=doc_options,
                                index=curr_idx,
                                format_func=lambda oid: doc_labels.get(oid, oid),
                                key=f"doc_pick_{session['id']}_{fid}",
                                label_visibility="collapsed",
                            )
                            if picked == "(None)":
                                new_f["attached_doc_id"] = None
                                new_f["value"] = ""
                                new_f["status"] = "Information Required"
                                new_f["source"] = "none"
                                new_f["source_ref"] = "Not found"
                            else:
                                doc_obj = next((d for d in documents if str(d.get("id")) == picked), None)
                                new_f["attached_doc_id"] = picked
                                new_f["value"] = str(doc_obj.get("label", picked)) if doc_obj else picked
                                new_f["source"] = "documents.json"
                                new_f["source_ref"] = str(doc_obj.get("label", picked)) if doc_obj else picked
                                if new_f.get("status") not in ("Approved", "Rejected"):
                                    new_f["status"] = (
                                        "Mapped" if doc_obj and doc_obj.get("verified") else "Needs verification"
                                    )
                        else:
                            if ftype in ("textarea", "declaration") or len(str(f.get("value") or "")) > 80:
                                new_val = st.text_area(
                                    label,
                                    value=str(f.get("value") or ""),
                                    key=f"val_edit_{session['id']}_{fid}",
                                    label_visibility="collapsed",
                                    height=80,
                                )
                            else:
                                new_val = st.text_input(
                                    label,
                                    value=str(f.get("value") or ""),
                                    key=f"val_edit_{session['id']}_{fid}",
                                    label_visibility="collapsed",
                                )
                            if new_val.strip() != str(f.get("value") or "").strip():
                                new_f["value"] = new_val.strip()
                                new_f["source"] = "manual" if new_val.strip() else "none"
                                new_f["source_ref"] = "User entered" if new_val.strip() else "Not found"
                                new_f["status"] = "Needs verification" if new_val.strip() else "Information Required"
                                new_f["missing_reason"] = ""
                                new_f["needed_document"] = ""

                        b1, b2, b3, b4 = st.columns(4)
                        with b1:
                            if st.button("Approve", key=f"app_f_{session['id']}_{fid}"):
                                new_f["status"] = "Approved"
                                new_f["user_decision"] = "approved"
                                update_form_session_fields(session["id"], [updated_map[str(x["field_id"])] for x in fields])
                                st.rerun()
                        with b2:
                            if st.button("Reject", key=f"rej_f_{session['id']}_{fid}"):
                                new_f["status"] = "Rejected"
                                new_f["user_decision"] = "rejected"
                                update_form_session_fields(session["id"], [updated_map[str(x["field_id"])] for x in fields])
                                st.rerun()
                        with b3:
                            if ftype in ("text", "textarea", "declaration", "other") and st.button(
                                "AI Draft", key=f"draft_f_{session['id']}_{fid}"
                            ):
                                try:
                                    with st.spinner("Drafting grounded response..."):
                                        draft_res = generate_field_draft_response(
                                            new_f, company=company, documents=documents, tender=tender_ctx
                                        )
                                        new_f["value"] = draft_res["draft"]
                                        new_f["status"] = "AI Draft"
                                        new_f["is_ai_draft"] = True
                                        new_f["source"] = "ai_draft"
                                        new_f["source_ref"] = "AI Draft (review required)"
                                        new_f["confidence"] = "Medium"
                                        update_form_session_fields(
                                            session["id"], [updated_map[str(x["field_id"])] for x in fields]
                                        )
                                    st.rerun()
                                except Exception as exc:
                                    st.error(f"Draft failed: {exc}")
                        with b4:
                            if new_f.get("value") and st.button("Save to Profile", key=f"sav_f_{session['id']}_{fid}"):
                                saved_key = save_user_value_to_company_profile(label, str(new_f["value"]))
                                if saved_key:
                                    st.success(f"Saved to `company.json` → `{saved_key}`.")
                                else:
                                    st.info("Store this detail inside Document Vault for reuse.")

    if st.button("Save All Edits & Re-Validate", type="primary", key=f"save_all_f_{session['id']}"):
        try:
            update_form_session_fields(session["id"], [updated_map[str(x["field_id"])] for x in fields])
            st.success("All edits saved and re-validated.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not save edits: {exc}")

    with st.container(border=True):
        st.markdown("**Human Approval & Completed Form Export**")
        st.caption(
            "TenderMind never signs with your DSC, never bypasses CAPTCHA/OTP/login, and never submits bids automatically. "
            "Verify every financial and legal declaration before downloading or entering on `tntenders.gov.in`."
        )
        if session.get("approved_by"):
            st.success(
                f"Form approved by **{session['approved_by']}** at `{session.get('approved_at', '')}`."
            )
        approver = st.text_input(
            "Form Approver Name",
            value=str(session.get("approved_by") or selected_tender.get("approved_by") or ""),
            key=f"form_approver_{session['id']}",
        )
        col_app, col_pdf, col_md, col_csv, col_portal = st.columns(5)
        with col_app:
            if st.button("Approve Filled Form", key=f"approve_form_{session['id']}", disabled=not validation["valid"]):
                try:
                    approve_form_session(session["id"], approver)
                    st.success("Form approved for manual portal entry.")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        with col_pdf:
            orig_path_str = session.get("source_pdf_path")
            if is_fillable and orig_path_str and Path(orig_path_str).is_file():
                populated_bytes = populate_fillable_pdf(Path(orig_path_str).read_bytes(), session)
                st.download_button(
                    "Download Filled PDF",
                    data=populated_bytes,
                    file_name=f"filled_{session.get('form_filename') or 'application.pdf'}",
                    mime="application/pdf",
                    key=f"dl_pdf_{session['id']}",
                )
            else:
                st.caption("Non-fillable PDF")
        with col_md:
            st.download_button(
                "Entry Sheet (.md)",
                data=export_entry_sheet_markdown(session),
                file_name=f"form_entry_{session['id'][:8]}.md",
                mime="text/markdown",
                key=f"dl_md_{session['id']}",
            )
        with col_csv:
            st.download_button(
                "Entry Sheet (.csv)",
                data=export_entry_sheet_csv(session),
                file_name=f"form_entry_{session['id'][:8]}.csv",
                mime="text/csv",
                key=f"dl_csv_{session['id']}",
            )
        with col_portal:
            st.link_button("Open TN Portal", "https://www.tntenders.gov.in/")


def _render_applications(applications: list[dict[str, Any]]) -> None:
    render_page_header(
        "Applications",
        "Track TN eProcurement public tender status separately from your private bidder-specific status.",
        right_badge=f"{len(applications)} tracked",
    )

    st.info(
        "Public tender checks only inspect reachable public pages on `tntenders.gov.in` and never bypass "
        "CAPTCHA, OTP, DSC, or bidder login. Private bidder status (bid acknowledgement, qualification, L1/L2) "
        "should be updated manually after checking the portal in your browser."
    )

    if not applications:
        with st.container(border=True):
            st.markdown('<div class="tm-section-title">No tracked applications yet</div>', unsafe_allow_html=True)
            st.write(
                "Approve a proposal draft in **Proposal & Approval**, then click "
                "**Add to Application Tracking** to begin monitoring it here."
            )
        return

    for idx, app in enumerate(applications):
        app_id = str(app.get("id", f"app_{idx}"))
        title = str(app.get("tender_title") or app.get("tender_url") or "Untitled Application")
        url = str(app.get("tender_url") or "")
        is_tn = is_tntenders_url(url)
        private_status = str(app.get("application_status") or "Draft Approved")
        public_status = str(app.get("public_tender_status") or "Unknown")
        tender_id = app.get("tender_id") or "Not recorded"
        bid_ref = app.get("bid_reference_id") or "Not recorded"
        next_deadline = app.get("next_deadline") or "Not set"
        last_check = app.get("last_public_check") or "Never"
        last_msg = str(app.get("last_public_message") or "")

        badges_html = (
            f'<div style="display:flex; flex-direction:column; align-items:flex-end; gap:0.35rem;">'
            f'<div style="font-size:0.72rem; color:#45464D;">App (Manual): {status_badge_html(private_status)}</div>'
            f'<div style="font-size:0.72rem; color:#45464D;">Portal (Public): {status_badge_html(public_status)}</div>'
            f'</div>'
        )
        st.markdown(
            f"""
            <div class="tm-card tm-tender-card">
                <div class="tm-tender-info">
                    <div class="tm-tender-title">{html.escape(clean_tender_title(title, url=url))}</div>
                    <div class="tm-tender-url">{tender_links_html(url)}</div>
                    <div class="tm-mono" style="color:#45464D; margin-top:0.35rem; font-size:0.76rem;">
                        Tender ID: {html.escape(str(tender_id))} · Bid Ref: {html.escape(str(bid_ref))} · Deadline: {html.escape(str(next_deadline))}
                    </div>
                </div>
                <div class="tm-tender-status">{badges_html}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        with st.expander(f"Manage & verify: {title}", expanded=False):
            col_public, col_private = st.columns(2)

            with col_public:
                st.markdown("**Public Portal Verification**")
                st.caption(f"Last checked: `{last_check}`")
                if last_msg:
                    st.caption(f"Result: {last_msg}")
                if is_tn:
                    allowed, wait_secs = can_run_manual_check(app)
                    if st.button(
                        "Check Status Now",
                        key=f"tn_check_{app_id}",
                        disabled=not allowed,
                    ):
                        with st.spinner("Checking public tntenders.gov.in page..."):
                            result = check_public_tender_status(
                                url,
                                previous_hash=app.get("last_public_hash"),
                            )
                            updated, verified_change = apply_public_check_result(
                                app_id,
                                result,
                                source="manual_public_check",
                            )
                            if verified_change:
                                append_alert(
                                    url,
                                    "tn_public_update",
                                    f"TN eProcurement update for {title}: {updated.get('public_tender_status', 'Updated')}",
                                )
                                st.success(result.get("message", "Verified public change detected."))
                            elif result.get("check_state") == "manual_required":
                                st.warning(result.get("message", "Manual verification required."))
                            elif result.get("check_state") == "load_failed":
                                st.error(result.get("message", "Portal could not be reached."))
                            else:
                                st.info(result.get("message", "No change detected."))
                        st.rerun()
                    if not allowed:
                        st.caption(f"Rate limit active — please wait ~{wait_secs}s before checking again.")
                    st.link_button("Open TN eProcurement Portal", "https://www.tntenders.gov.in/")
                else:
                    st.caption("Public auto-check applies only to `tntenders.gov.in` links.")

            with col_private:
                st.markdown("**Update Private Application Status (Manual)**")
                current_idx = (
                    APPLICATION_STATUSES.index(private_status)
                    if private_status in APPLICATION_STATUSES
                    else 0
                )
                with st.form(key=f"app_update_form_{app_id}"):
                    new_status = st.selectbox(
                        "Application Status",
                        options=list(APPLICATION_STATUSES),
                        index=current_idx,
                    )
                    new_bid_ref = st.text_input(
                        "Bid Reference / Acknowledgement ID",
                        value=str(app.get("bid_reference_id") or ""),
                    )
                    new_tender_id = st.text_input(
                        "Tender ID",
                        value=str(app.get("tender_id") or ""),
                    )
                    new_deadline = st.text_input(
                        "Next Deadline (YYYY-MM-DD)",
                        value=str(app.get("next_deadline") or ""),
                    )
                    new_note = st.text_area(
                        "Note / Verification Details",
                        value=str(app.get("notes") or ""),
                        height=70,
                    )
                    if st.form_submit_button("Save Status Update", type="primary"):
                        try:
                            record_application_status_update(
                                application_id=app_id,
                                new_status=new_status,
                                note=new_note,
                                source="user",
                                bid_reference_id=new_bid_ref,
                                tender_id=new_tender_id,
                                next_deadline=new_deadline,
                            )
                            st.success("Application status saved.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Could not update status: {exc}")

            history = app.get("history", [])
            if history:
                st.markdown("**Status History**")
                for entry in reversed(history):
                    ts = entry.get("timestamp", "")
                    src = entry.get("source", "")
                    field = entry.get("field", "")
                    old_v = entry.get("old_value")
                    new_v = entry.get("new_value")
                    note_txt = entry.get("note", "")
                    change_desc = f"{old_v} → {new_v}" if old_v is not None else str(new_v)
                    line = f"- `{ts}` · **{field}**: {change_desc} *(source: {src})*"
                    if note_txt:
                        line += f" — {note_txt}"
                    st.markdown(line)


def _render_company_profile(company: dict[str, Any]) -> None:
    company = normalize_company_profile(company)
    uploaded_docs, total_docs = get_compliance_completion_counts(company)
    render_page_header(
        "Company Profile",
        "Complete company, financial, project, technical, and compliance records used across matching, drafting, and form filling.",
        right_badge=f"{uploaded_docs}/{total_docs} Docs · {company.get('state') or 'India'}",
    )

    with st.container(border=True):
        st.markdown(
            f'<div class="tm-section-title">{html.escape(str(company.get("name") or "Not configured"))}</div>',
            unsafe_allow_html=True,
        )
        st.markdown(company_profile_stats_html(company), unsafe_allow_html=True)

    prev_count = len(company.get("previous_projects") or [])
    curr_count = len(company.get("current_projects") or [])
    section_items = [
        ("basic", "1. Basic Information"),
        ("fin", "2. Financial Details"),
        ("prev", f"3. Previous Projects ({prev_count})"),
        ("curr", f"4. Current Projects ({curr_count})"),
        ("tech", "5. Technical Capability"),
        ("docs", f"6. Documents & Compliance ({uploaded_docs}/{total_docs})"),
    ]
    if "company_profile_section" not in st.session_state:
        st.session_state["company_profile_section"] = "basic"
    active_section = st.session_state["company_profile_section"]

    with st.container(border=True):
        st.caption("Select a profile section to view or edit:")
        row1 = st.columns(3)
        for idx, (sec_key, sec_label) in enumerate(section_items[:3]):
            with row1[idx]:
                if st.button(
                    sec_label,
                    key=f"cp_nav_{sec_key}",
                    type="primary" if active_section == sec_key else "secondary",
                    use_container_width=True,
                ):
                    st.session_state["company_profile_section"] = sec_key
                    st.rerun()
        row2 = st.columns(3)
        for idx, (sec_key, sec_label) in enumerate(section_items[3:]):
            with row2[idx]:
                if st.button(
                    sec_label,
                    key=f"cp_nav_{sec_key}",
                    type="primary" if active_section == sec_key else "secondary",
                    use_container_width=True,
                ):
                    st.session_state["company_profile_section"] = sec_key
                    st.rerun()

    # ── 1. Basic Information ──────────────────────────────────────────────
    if active_section == "basic":
        with st.container(border=True):
            st.markdown('<div class="tm-section-title">1. Basic Information</div>', unsafe_allow_html=True)
            with st.form("company_basic_info_form"):
                b_col1, b_col2 = st.columns(2)
                with b_col1:
                    edit_name = st.text_input("Company name *", value=str(company.get("name", "")))
                with b_col2:
                    cur_const = str(company.get("business_constitution", ""))
                    const_opts = list(BUSINESS_CONSTITUTION_OPTIONS)
                    if cur_const and cur_const not in const_opts:
                        const_opts.append(cur_const)
                    edit_constitution = st.selectbox(
                        "Business constitution",
                        options=const_opts,
                        index=const_opts.index(cur_const) if cur_const in const_opts else 0,
                    )

                b_col3, b_col4, b_col5 = st.columns(3)
                with b_col3:
                    cur_year = int(company.get("year_of_establishment") or 0)
                    max_yr = date.today().year
                    edit_yoe = st.number_input(
                        "Year of establishment",
                        min_value=0,
                        max_value=max_yr,
                        value=cur_year if 0 <= cur_year <= max_yr else 0,
                        step=1,
                        help="Enter 4-digit year (e.g., 2018), or 0 if not set.",
                    )
                with b_col4:
                    edit_pan = st.text_input("PAN", value=str(company.get("pan", "")), max_chars=10)
                with b_col5:
                    edit_gstin = st.text_input("GSTIN", value=str(company.get("gstin", "")), max_chars=15)

                edit_reg_address = st.text_area(
                    "Registered address",
                    value=str(company.get("registered_address", "")),
                    height=80,
                )

                cur_cats = [str(c) for c in (company.get("business_category") or [])]
                cat_opts = list(BUSINESS_CATEGORY_OPTIONS)
                for c in cur_cats:
                    if c not in cat_opts:
                        cat_opts.append(c)
                edit_categories = st.multiselect(
                    "Business category",
                    options=cat_opts,
                    default=cur_cats,
                )

                govt_reg = company.get("govt_contractor_registration") or {}
                g_col1, g_col2 = st.columns([1, 2])
                with g_col1:
                    edit_govt_reg = st.radio(
                        "Government contractor registration",
                        options=["No", "Yes"],
                        index=1 if govt_reg.get("registered") else 0,
                        horizontal=True,
                    )
                with g_col2:
                    edit_govt_details = st.text_input(
                        "Registration details (Class / Department / Reg. No. / Validity)",
                        value=str(govt_reg.get("details", "")),
                        placeholder="e.g., Class I Contractor, PWD Tamil Nadu, Reg #12345, valid till 2028",
                    )

                st.markdown("#### Contact & Location")
                c_loc1, c_loc2, c_loc3, c_loc4 = st.columns(4)
                with c_loc1:
                    edit_state = st.text_input("State", value=str(company.get("state", "")))
                with c_loc2:
                    edit_city = st.text_input("City", value=str(company.get("city", "")))
                with c_loc3:
                    edit_email = st.text_input("Email", value=str(company.get("email", "")))
                with c_loc4:
                    edit_phone = st.text_input("Phone", value=str(company.get("phone", "")))

                if st.form_submit_button("Save Basic Information", type="primary"):
                    if not edit_name.strip():
                        st.error("Company name cannot be empty.")
                    elif edit_yoe != 0 and (edit_yoe < 1900 or edit_yoe > date.today().year):
                        st.error(f"Year of establishment must be between 1900 and {date.today().year}.")
                    else:
                        updated = {
                            **company,
                            "name": edit_name.strip(),
                            "business_constitution": edit_constitution,
                            "year_of_establishment": int(edit_yoe),
                            "pan": edit_pan.strip().upper(),
                            "gstin": edit_gstin.strip().upper(),
                            "registered_address": edit_reg_address.strip(),
                            "address": edit_reg_address.strip(),
                            "business_category": edit_categories,
                            "business": ", ".join(edit_categories) if edit_categories else str(company.get("business", "")),
                            "govt_contractor_registration": {
                                "registered": edit_govt_reg == "Yes",
                                "details": edit_govt_details.strip(),
                            },
                            "state": edit_state.strip(),
                            "city": edit_city.strip(),
                            "email": edit_email.strip(),
                            "phone": edit_phone.strip(),
                        }
                        persist_company_profile(updated)
                        st.success("Basic information saved.")
                        st.rerun()

    # ── 2. Financial Details ──────────────────────────────────────────────
    elif active_section == "fin":
        with st.container(border=True):
            st.markdown('<div class="tm-section-title">2. Financial Details (INR ₹)</div>', unsafe_allow_html=True)
            with st.form("company_financial_form"):
                st.markdown("#### Annual Turnover")
                f_col1, f_col2, f_col3 = st.columns(3)
                with f_col1:
                    t_23_24 = st.number_input(
                        "Annual turnover (2023–24)",
                        min_value=0.0,
                        value=float(company.get("turnover_2023_24", 0.0) or 0.0),
                        step=100000.0,
                        format="%.2f",
                    )
                with f_col2:
                    t_24_25 = st.number_input(
                        "Annual turnover (2024–25)",
                        min_value=0.0,
                        value=float(company.get("turnover_2024_25", 0.0) or 0.0),
                        step=100000.0,
                        format="%.2f",
                    )
                with f_col3:
                    t_25_26 = st.number_input(
                        "Annual turnover (2025–26)",
                        min_value=0.0,
                        value=float(company.get("turnover_2025_26", 0.0) or 0.0),
                        step=100000.0,
                        format="%.2f",
                    )

                st.markdown("#### Profit After Tax (PAT) for Last 5 Years")
                pat_map = company.get("pat_last_5_years") or {}
                pat_cols = st.columns(5)
                pat_inputs: dict[str, float] = {}
                for idx, fy in enumerate(PAT_YEARS):
                    with pat_cols[idx]:
                        pat_inputs[fy] = st.number_input(
                            f"PAT ({fy})",
                            value=float(pat_map.get(fy, 0.0) or 0.0),
                            step=50000.0,
                            format="%.2f",
                        )

                st.markdown("#### Solvency & Works Capacity")
                s_col1, s_col2, s_col3 = st.columns(3)
                with s_col1:
                    solvency_amt = st.number_input(
                        "Solvency amount",
                        min_value=0.0,
                        value=float(company.get("solvency_amount", 0.0) or 0.0),
                        step=100000.0,
                        format="%.2f",
                    )
                with s_col2:
                    max_works_7yr = st.number_input(
                        "Maximum annual turnover in works (last 7 years)",
                        min_value=0.0,
                        value=float(company.get("max_annual_turnover_works_7yr", 0.0) or 0.0),
                        step=100000.0,
                        format="%.2f",
                    )
                with s_col3:
                    existing_commit = st.number_input(
                        "Existing project commitments",
                        min_value=0.0,
                        value=float(company.get("existing_project_commitments", 0.0) or 0.0),
                        step=100000.0,
                        format="%.2f",
                    )

                if st.form_submit_button("Save Financial Details", type="primary"):
                    updated = {
                        **company,
                        "turnover_2023_24": float(t_23_24),
                        "turnover_2024_25": float(t_24_25),
                        "turnover_2025_26": float(t_25_26),
                        "pat_last_5_years": {fy: float(v) for fy, v in pat_inputs.items()},
                        "solvency_amount": float(solvency_amt),
                        "max_annual_turnover_works_7yr": float(max_works_7yr),
                        "existing_project_commitments": float(existing_commit),
                    }
                    persist_company_profile(updated)
                    st.success("Financial details saved.")
                    st.rerun()

    # ── 3. Previous Project Experience ────────────────────────────────────
    elif active_section == "prev":
        with st.container(border=True):
            st.markdown('<div class="tm-section-title">3. Previous Project Experience</div>', unsafe_allow_html=True)
            prev_projects = company.get("previous_projects") or []
            if prev_projects:
                for idx, proj in enumerate(prev_projects):
                    if not isinstance(proj, dict):
                        continue
                    pid = str(proj.get("id") or idx)
                    with st.container(border=True):
                        p_top1, p_top2 = st.columns([5, 1])
                        with p_top1:
                            st.markdown(
                                f"**{html.escape(str(proj.get('project_name') or 'Untitled'))}** · "
                                f"{html.escape(str(proj.get('client_name') or 'N/A'))}"
                            )
                            st.caption(
                                f"Category: {proj.get('project_category') or 'N/A'} · "
                                f"Value: ₹{float(proj.get('contract_value') or 0):,.2f} · "
                                f"Completed: {proj.get('completion_date') or 'N/A'} · "
                                f"Status: {proj.get('project_status') or 'N/A'}"
                            )
                            cert_notes = []
                            if proj.get("completion_certificate_name"):
                                cert_notes.append(f"Completion Cert: `{proj['completion_certificate_name']}`")
                            if proj.get("performance_certificate_name"):
                                cert_notes.append(f"Performance Cert: `{proj['performance_certificate_name']}`")
                            if cert_notes:
                                st.markdown(" | ".join(cert_notes))
                        with p_top2:
                            if st.button("Remove", key=f"del_prev_proj_{pid}"):
                                persist_company_profile(remove_previous_project(company, pid))
                                st.success("Previous project removed.")
                                st.rerun()
            else:
                st.caption("No previous projects added yet. Use the form below to add one.")

            st.markdown("#### Add Previous Project")
            with st.form("add_prev_project_form", clear_on_submit=True):
                pp1, pp2 = st.columns(2)
                with pp1:
                    p_name = st.text_input("Project name *")
                    p_cat = st.selectbox("Project category", options=list(PROJECT_CATEGORY_OPTIONS))
                    p_date = st.date_input("Completion date", value=date.today())
                with pp2:
                    p_client = st.text_input("Client name *")
                    p_val = st.number_input("Contract value (₹)", min_value=0.0, step=100000.0, format="%.2f")
                    p_status = st.selectbox("Project status", options=list(PROJECT_STATUS_OPTIONS))

                up1, up2 = st.columns(2)
                with up1:
                    comp_cert_file = st.file_uploader(
                        "Completion certificate (PDF)",
                        type=["pdf"],
                        key="prev_proj_comp_cert",
                    )
                with up2:
                    perf_cert_file = st.file_uploader(
                        "Performance certificate (PDF)",
                        type=["pdf"],
                        key="prev_proj_perf_cert",
                    )

                if st.form_submit_button("Add Previous Project", type="primary"):
                    if not p_name.strip() or not p_client.strip():
                        st.error("Project name and Client name are required.")
                    else:
                        comp_doc_id = None
                        comp_doc_name = None
                        if comp_cert_file is not None:
                            doc_rec = save_profile_pdf_to_vault(
                                comp_cert_file.name,
                                comp_cert_file.read(),
                                label=f"Completion Certificate - {p_name.strip()}",
                                doc_type="Experience Certificate",
                            )
                            comp_doc_id = doc_rec["id"]
                            comp_doc_name = comp_cert_file.name

                        perf_doc_id = None
                        perf_doc_name = None
                        if perf_cert_file is not None:
                            doc_rec = save_profile_pdf_to_vault(
                                perf_cert_file.name,
                                perf_cert_file.read(),
                                label=f"Performance Certificate - {p_name.strip()}",
                                doc_type="Performance Certificate",
                            )
                            perf_doc_id = doc_rec["id"]
                            perf_doc_name = perf_cert_file.name

                        updated = add_previous_project(
                            company,
                            {
                                "project_name": p_name.strip(),
                                "client_name": p_client.strip(),
                                "project_category": p_cat,
                                "contract_value": float(p_val),
                                "completion_date": p_date.isoformat(),
                                "project_status": p_status,
                                "completion_certificate_doc_id": comp_doc_id,
                                "completion_certificate_name": comp_doc_name,
                                "performance_certificate_doc_id": perf_doc_id,
                                "performance_certificate_name": perf_doc_name,
                            },
                        )
                        persist_company_profile(updated)
                        st.success(f"Added previous project: {p_name.strip()}")
                        st.rerun()

    # ── 4. Current Projects ───────────────────────────────────────────────
    elif active_section == "curr":
        with st.container(border=True):
            st.markdown('<div class="tm-section-title">4. Current Projects</div>', unsafe_allow_html=True)
            curr_projects = company.get("current_projects") or []
            if curr_projects:
                total_remaining = sum(float(p.get("remaining_work_value") or 0) for p in curr_projects if isinstance(p, dict))
                st.caption(f"{len(curr_projects)} active project(s) · Total remaining work value: ₹{total_remaining:,.2f}")
                for idx, proj in enumerate(curr_projects):
                    if not isinstance(proj, dict):
                        continue
                    pid = str(proj.get("id") or idx)
                    with st.container(border=True):
                        c_top1, c_top2 = st.columns([5, 1])
                        with c_top1:
                            st.markdown(
                                f"**{html.escape(str(proj.get('project_name') or 'Untitled'))}** · "
                                f"{html.escape(str(proj.get('client_name') or 'N/A'))}"
                            )
                            st.caption(
                                f"Contract Value: ₹{float(proj.get('contract_value') or 0):,.2f} · "
                                f"Remaining Work Value: ₹{float(proj.get('remaining_work_value') or 0):,.2f} · "
                                f"Expected Completion: {proj.get('expected_completion_date') or 'N/A'}"
                            )
                        with c_top2:
                            if st.button("Remove", key=f"del_curr_proj_{pid}"):
                                persist_company_profile(remove_current_project(company, pid))
                                st.success("Current project removed.")
                                st.rerun()
            else:
                st.caption("No current projects added yet.")

            st.markdown("#### Add Current Project")
            with st.form("add_curr_project_form", clear_on_submit=True):
                cp1, cp2 = st.columns(2)
                with cp1:
                    cp_name = st.text_input("Project name *")
                    cp_val = st.number_input("Contract value (₹)", min_value=0.0, step=100000.0, format="%.2f")
                    cp_date = st.date_input("Expected completion date", value=date.today())
                with cp2:
                    cp_client = st.text_input("Client name *")
                    cp_rem = st.number_input("Remaining work value (₹)", min_value=0.0, step=100000.0, format="%.2f")

                if st.form_submit_button("Add Current Project", type="primary"):
                    if not cp_name.strip() or not cp_client.strip():
                        st.error("Project name and Client name are required.")
                    else:
                        updated = add_current_project(
                            company,
                            {
                                "project_name": cp_name.strip(),
                                "client_name": cp_client.strip(),
                                "contract_value": float(cp_val),
                                "remaining_work_value": float(cp_rem),
                                "expected_completion_date": cp_date.isoformat(),
                            },
                        )
                        persist_company_profile(updated)
                        st.success(f"Added current project: {cp_name.strip()}")
                        st.rerun()

    # ── 5. Technical Capability ───────────────────────────────────────────
    elif active_section == "tech":
        with st.container(border=True):
            st.markdown('<div class="tm-section-title">5. Technical Capability</div>', unsafe_allow_html=True)
            tech = company.get("technical_capability") or {}
            with st.form("company_tech_capability_form"):
                t_col1, t_col2, t_col3 = st.columns(3)
                with t_col1:
                    t_total = st.number_input(
                        "Total technical personnel",
                        min_value=0,
                        value=int(tech.get("total_technical_personnel") or 0),
                        step=1,
                    )
                with t_col2:
                    t_eng = st.number_input(
                        "Qualified engineers",
                        min_value=0,
                        value=int(tech.get("qualified_engineers") or 0),
                        step=1,
                    )
                with t_col3:
                    t_skilled = st.number_input(
                        "Skilled workforce",
                        min_value=0,
                        value=int(tech.get("skilled_workforce") or 0),
                        step=1,
                    )

                t_machinery = st.text_area(
                    "Available machinery/equipment",
                    value=str(tech.get("available_machinery_equipment") or ""),
                    placeholder="List owned/leased machinery, testing equipment, vehicles, servers, etc.",
                    height=90,
                )
                t_certs = st.text_area(
                    "Quality and safety certifications",
                    value=str(tech.get("quality_safety_certifications") or ""),
                    placeholder="e.g., ISO 9001:2015, ISO 14001, ISO 45001, CMMI Level 3",
                    height=90,
                )

                if st.form_submit_button("Save Technical Capability", type="primary"):
                    updated = {
                        **company,
                        "technical_capability": {
                            "total_technical_personnel": int(t_total),
                            "qualified_engineers": int(t_eng),
                            "skilled_workforce": int(t_skilled),
                            "available_machinery_equipment": t_machinery.strip(),
                            "quality_safety_certifications": t_certs.strip(),
                        },
                    }
                    persist_company_profile(updated)
                    st.success("Technical capability saved.")
                    st.rerun()

    # ── 6. Documents & Compliance ─────────────────────────────────────────
    elif active_section == "docs":
        with st.container(border=True):
            st.markdown('<div class="tm-section-title">6. Documents & Compliance Checklist</div>', unsafe_allow_html=True)
            st.caption(
                f"Upload PDF documents for each compliance requirement ({uploaded_docs} of {total_docs} uploaded). "
                "Uploaded files are automatically stored in the Document Vault for tender form filling."
            )
            comp_docs = company.get("compliance_documents") or {}
            for item in COMPLIANCE_DOCUMENT_ITEMS:
                dkey = item["key"]
                dlabel = item["label"]
                dtype = item["doc_type"]
                existing_doc = comp_docs.get(dkey)
                is_done = bool(existing_doc)
                badge = (
                    status_badge_html("Mapped").replace("Mapped", "Uploaded")
                    if is_done
                    else status_badge_html("Needs verification").replace("Needs verification", "Pending")
                )

                with st.container(border=True):
                    c1, c2, c3 = st.columns([3, 3, 1.5])
                    with c1:
                        st.markdown(f"**{html.escape(dlabel)}** &nbsp; {badge}", unsafe_allow_html=True)
                        if is_done:
                            st.caption(f"File: `{existing_doc.get('file_name', 'document.pdf')}`")
                    with c2:
                        pdf_file = st.file_uploader(
                            f"Upload {dlabel} (PDF)",
                            type=["pdf"],
                            key=f"comp_doc_up_{dkey}",
                            label_visibility="collapsed",
                        )
                    with c3:
                        if st.button("Save PDF", key=f"comp_doc_save_{dkey}", use_container_width=True):
                            if pdf_file is None:
                                st.warning("Choose a PDF file first.")
                            else:
                                doc_rec = save_profile_pdf_to_vault(
                                    pdf_file.name,
                                    pdf_file.read(),
                                    label=dlabel,
                                    doc_type=dtype,
                                )
                                updated = attach_compliance_document(company, dkey, doc_rec)
                                persist_company_profile(updated)
                                st.success(f"Uploaded {dlabel}.")
                                st.rerun()

    st.markdown('<div class="tm-section-title">Certificates & Document Vault</div>', unsafe_allow_html=True)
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
            st.markdown('<div class="tm-section-title">Past project summaries (for AI matching)</div>', unsafe_allow_html=True)
            projects = company.get("past_projects", [])
            if projects:
                for proj in projects:
                    st.write(f"- {proj}")
            else:
                st.caption("No past projects recorded in `data/company.json`.")

    st.markdown('<div class="tm-section-title">Document Vault</div>', unsafe_allow_html=True)
    documents = load_documents()
    with st.container(border=True):
        st.caption(
            "Upload supporting company documents (e.g., ISO certificate, PAN, GST, balance sheet) "
            "so the Application Form Filling Assistant can map them to `file_upload` fields."
        )
        with st.form("vault_upload_form", clear_on_submit=True):
            v_col1, v_col2, v_col3 = st.columns(3)
            with v_col1:
                doc_label = st.text_input("Document Label", placeholder="e.g., ISO 9001 Certificate")
            with v_col2:
                doc_type = st.selectbox(
                    "Document Type",
                    ["ISO Certificate", "PAN", "GST Certificate", "Balance Sheet", "Turnover Certificate", "Work Order", "Experience Certificate", "Other"],
                )
            with v_col3:
                doc_expires = st.text_input("Expiry Date (YYYY-MM-DD, optional)", placeholder="2027-06-30")
            doc_file = st.file_uploader("Upload Supporting File", type=["pdf", "png", "jpg", "jpeg"])
            doc_verified = st.checkbox("I verify this document is current and accurate", value=True)
            if st.form_submit_button("Add to Document Vault", type="primary"):
                if not doc_label.strip():
                    st.error("Please enter a document label.")
                elif doc_file is None:
                    st.error("Please choose a file to upload.")
                else:
                    doc_id = str(uuid.uuid4())
                    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", doc_file.name)
                    dest = get_documents_dir() / f"{doc_id[:8]}_{safe_name}"
                    dest.write_bytes(doc_file.read())
                    upsert_document(
                        {
                            "id": doc_id,
                            "label": doc_label.strip(),
                            "doc_type": doc_type,
                            "file_path": str(dest),
                            "expires": doc_expires.strip() or None,
                            "verified": bool(doc_verified),
                            "uploaded_at": now_ist_iso(),
                        }
                    )
                    st.success(f"Added **{doc_label.strip()}** to Document Vault.")
                    st.rerun()

        if documents:
            today_str = date.today().isoformat()
            for doc in documents:
                doc_id = str(doc.get("id", ""))
                doc_path = str(doc.get("file_path") or "")
                exp = str(doc.get("expires") or "")
                if exp and exp < today_str:
                    badge = status_badge_html("Expired")
                elif doc.get("verified"):
                    badge = status_badge_html("Mapped").replace("Mapped", "Verified")
                else:
                    badge = status_badge_html("Needs verification")
                st.markdown(
                    f'<div style="display:flex; justify-content:space-between; align-items:center; padding:0.45rem 0; border-bottom:1px solid #E4E2DD; gap:0.75rem;">'
                    f'<div><strong>{html.escape(str(doc.get("label", "")))}</strong> '
                    f'<span class="tm-mono" style="color:#45464D; font-size:0.75rem;">· {html.escape(str(doc.get("doc_type", "")))}'
                    f'{f" · expires {html.escape(exp)}" if exp else ""}</span></div>{badge}</div>',
                    unsafe_allow_html=True,
                )
                with st.expander(f"Extracted facts: {doc.get('label', '')}", expanded=False):
                    if doc_path.lower().endswith(".pdf") and Path(doc_path).is_file():
                        if st.button("Extract Structured Facts", key=f"extract_doc_{doc_id}"):
                            try:
                                with st.spinner("Extracting facts from document..."):
                                    facts = extract_company_document_facts(doc_path, doc)
                                    updated_doc = dict(doc)
                                    updated_doc["extracted_facts"] = facts
                                    upsert_document(updated_doc)
                                st.success(f"Extracted {len(facts)} fact(s). Review and approve below.")
                                st.rerun()
                            except Exception as exc:
                                st.error(f"Could not extract facts: {exc}")
                    else:
                        st.caption("Structured extraction currently supports selectable-text PDFs.")

                    facts = doc.get("extracted_facts") or []
                    if facts:
                        for f_idx, fact in enumerate(facts):
                            approved = bool(fact.get("approved"))
                            f_badge = status_badge_html("Approved") if approved else status_badge_html("Needs verification")
                            fc1, fc2 = st.columns([3, 1])
                            with fc1:
                                st.markdown(
                                    f"**{html.escape(str(fact.get('field', '')))}**: {html.escape(str(fact.get('value', '')))} "
                                    f"{f_badge}<br/>"
                                    f'<span class="tm-mono" style="font-size:0.72rem; color:#45464D;">'
                                    f'p.{fact.get("page", "?")} · {html.escape(str(fact.get("confidence", "Medium")))} confidence</span>',
                                    unsafe_allow_html=True,
                                )
                            with fc2:
                                btn_txt = "Unapprove" if approved else "Approve Fact"
                                if st.button(btn_txt, key=f"fact_app_{doc_id}_{f_idx}"):
                                    updated_doc = dict(doc)
                                    new_facts = [dict(x) for x in facts]
                                    new_facts[f_idx]["approved"] = not approved
                                    new_facts[f_idx]["verified"] = not approved
                                    updated_doc["extracted_facts"] = new_facts
                                    upsert_document(updated_doc)
                                    st.rerun()
                    else:
                        st.caption("No facts extracted yet.")
        else:
            st.caption("No supporting documents uploaded yet.")


def main() -> None:
    inject_stitch_theme()

    company = load_json("company.json", {})
    seen: dict[str, str] = load_json("seen.json", {})
    results: list[dict[str, Any]] = load_json("results.json", [])
    watchlist: list[dict[str, str]] = load_json("watchlist.json", [])
    alerts: list[dict[str, Any]] = load_json("alerts.json", [])
    applications: list[dict[str, Any]] = load_applications()

    qualifying_count = sum(
        1 for r in results if score_report(r.get("report", []), deadline=r.get("deadline"))["listed"]
    )

    if "tm_active_view" not in st.session_state:
        st.session_state["tm_active_view"] = "Dashboard"

    view = st.session_state["tm_active_view"]
    clicked = render_sidebar(company, active_view=view)
    if clicked is not None:
        if clicked == "Matches":
            st.switch_page("pages/matches.py")
        else:
            st.session_state["tm_active_view"] = clicked
            st.rerun()

    if view == "Dashboard":
        _render_dashboard(
            company,
            seen,
            results,
            watchlist,
            alerts,
            qualifying_count,
            len(applications),
        )
    elif view == "Tenders":
        _render_tenders(company, seen, results)
    elif view == "Eligibility Report":
        _render_eligibility_report(results)
    elif view == "Proposal & Approval":
        _render_proposal_approval(company, results)
    elif view == "Applications":
        _render_applications(applications)
    elif view == "Company Profile":
        _render_company_profile(company)


if __name__ == "__main__":
    main()