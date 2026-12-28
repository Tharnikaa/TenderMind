"""Unit tests for the complete AI-powered Application Form Filling System."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest

TENDERMIND_DIR = Path(__file__).resolve().parent.parent / "tendermind"
if str(TENDERMIND_DIR) not in sys.path:
    sys.path.insert(0, str(TENDERMIND_DIR))

import form_assistant
import storage


@pytest.fixture()
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(storage, "DATA_DIR", data_dir)
    return data_dir


def _make_pdf_bytes(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    if text:
        page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def _make_fillable_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 70), "Bidder Name")
    w1 = pymupdf.Widget()
    w1.field_name = "bidder_name"
    w1.field_label = "Bidder Name"
    w1.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w1.rect = pymupdf.Rect(180, 55, 420, 75)
    page.add_widget(w1)

    page.insert_text((72, 110), "Annual Turnover")
    w2 = pymupdf.Widget()
    w2.field_name = "annual_turnover"
    w2.field_label = "Annual Turnover"
    w2.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w2.rect = pymupdf.Rect(180, 95, 420, 115)
    page.add_widget(w2)

    data = doc.tobytes()
    doc.close()
    return data


def test_extract_form_fields_rejects_scanned_pdf() -> None:
    blank_pdf = _make_pdf_bytes("")
    with pytest.raises(ValueError, match="OCR is not supported"):
        form_assistant.extract_form_fields(blank_pdf)


def test_extract_form_fields_verifies_labels_and_dedupes() -> None:
    pdf_bytes = _make_pdf_bytes("Bidder Name:\nAnnual Turnover:\nPAN Number:")
    mocked_fields = [
        {"label": "Bidder Name", "section": "Company Details", "page": 1, "field_type": "text", "required": True},
        {"label": "Bidder Name", "section": "Company Details", "page": 1, "field_type": "text", "required": True},
        {"label": "Annual Turnover", "section": "Financial Details", "page": 1, "field_type": "currency_inr", "required": True},
        {"label": "Missing Label", "section": "Tender-Specific Questions", "page": 1, "field_type": "text", "required": False},
    ]
    with patch("form_assistant.ask_llm_json", return_value=mocked_fields):
        fields = form_assistant.extract_form_fields(pdf_bytes)

    assert len(fields) == 3
    assert fields[0]["source_label_verified"] is True
    assert fields[1]["field_type"] == "currency_inr"
    assert fields[2]["source_label_verified"] is False


def test_extract_company_document_facts_unverified_by_default() -> None:
    pdf_bytes = _make_pdf_bytes("GSTIN: 33ABCDE1234F1Z5\nFY 2024-25 Turnover: 8000000")
    mocked = [
        {"field": "GSTIN", "value": "33ABCDE1234F1Z5", "page": 1, "confidence": "High", "expires": None},
        {"field": "FY 2024-25 Turnover", "value": "8000000", "page": 1, "confidence": "High", "expires": None},
    ]
    with patch("form_assistant.ask_llm_json", return_value=mocked):
        facts = form_assistant.extract_company_document_facts(
            pdf_bytes, {"id": "doc-1", "label": "GST Cert", "doc_type": "GST Certificate"}
        )
    assert len(facts) == 2
    assert facts[0]["verified"] is False
    assert facts[0]["approved"] is False
    assert facts[0]["document_name"] == "GST Cert"


def test_acroform_detection_and_actual_pdf_population() -> None:
    raw_pdf = _make_fillable_pdf_bytes()
    analysis = form_assistant.analyze_application_form(raw_pdf)
    assert analysis["is_fillable_pdf"] is True
    assert analysis["form_format"] == "pdf_acroform"
    assert len(analysis["fields"]) == 2

    company = {"name": "Sample Tech Pvt Ltd", "turnover": 8000000}
    mapped = form_assistant.map_fields_to_company(analysis["fields"], company=company, documents=[], use_llm=False)
    filled_bytes = form_assistant.populate_fillable_pdf(raw_pdf, {"fields": mapped})

    # Re-open populated PDF and verify actual field values were written.
    check_doc = pymupdf.open(stream=filled_bytes, filetype="pdf")
    values = {w.field_name: w.field_value for w in check_doc[0].widgets()}
    check_doc.close()
    assert values["bidder_name"] == "Sample Tech Pvt Ltd"
    assert values["annual_turnover"] == "8000000"


def test_map_fields_with_extracted_facts_and_average_turnover() -> None:
    company = {
        "name": "Sample Tech Pvt Ltd",
        "business": "software development",
        "state": "Tamil Nadu",
        "turnover": 8000000,
        "experience_years": 4,
        "certificates": [{"name": "ISO 9001", "expires": "2027-06-30"}],
        "past_projects": ["E-gov portal (2023)"],
    }
    docs = [
        {
            "id": "d1",
            "label": "ISO 9001 Certificate",
            "doc_type": "ISO Certificate",
            "expires": "2027-06-30",
            "verified": True,
            "extracted_facts": [
                {"field": "FY 2023-24 Turnover", "value": "6000000", "document_name": "CA Cert", "page": 1, "confidence": "High", "approved": True},
                {"field": "FY 2024-25 Turnover", "value": "8000000", "document_name": "CA Cert", "page": 1, "confidence": "High", "approved": True},
            ],
        },
        {"id": "d2", "label": "Expired GST", "doc_type": "GST Certificate", "expires": "2024-01-01", "verified": True},
    ]
    fields = [
        {"field_id": "f1", "label": "Bidder Name", "section": "Company Details", "page": 1, "field_type": "text", "required": True},
        {"field_id": "f2", "label": "Average Annual Turnover", "section": "Financial Details", "page": 1, "field_type": "currency_inr", "required": True},
        {"field_id": "f3", "label": "PAN Number", "section": "Registration and Certifications", "page": 1, "field_type": "pan", "required": True},
        {"field_id": "f4", "label": "Upload ISO 9001", "section": "Supporting Documents", "page": 1, "field_type": "file_upload", "required": True},
        {"field_id": "f5", "label": "Upload GST Certificate", "section": "Supporting Documents", "page": 1, "field_type": "file_upload", "required": True},
    ]
    mapped = form_assistant.map_fields_to_company(
        fields, company=company, documents=docs, today=date(2026, 12, 28), use_llm=False
    )
    by_id = {f["field_id"]: f for f in mapped}
    assert by_id["f1"]["value"] == "Sample Tech Pvt Ltd" and by_id["f1"]["status"] == "Mapped"
    assert by_id["f2"]["value"] == "7000000" and by_id["f2"]["calculation"] is not None
    assert by_id["f3"]["value"] == "" and by_id["f3"]["status"] == "Information Required"
    assert by_id["f3"]["missing_reason"] != ""
    assert by_id["f4"]["attached_doc_id"] == "d1" and by_id["f4"]["status"] == "Mapped"
    assert by_id["f5"]["attached_doc_id"] == "d2" and by_id["f5"]["status"] == "Expired"


def test_generate_field_draft_response() -> None:
    with patch(
        "form_assistant.ask_llm_json",
        return_value={"draft": "Executed e-gov portal (2023). [TO VERIFY: SLA metrics]", "missing_notes": ["SLA metrics"]},
    ):
        res = form_assistant.generate_field_draft_response(
            {"label": "Execution Methodology", "section": "Technical Capabilities"},
            company={"name": "Sample Tech Pvt Ltd"},
            documents=[],
            tender={"title": "Portal RFP"},
        )
    assert "TO VERIFY" in res["draft"]
    assert res["missing_notes"] == ["SLA metrics"]


def test_validate_form_fields_formats_and_completion() -> None:
    fields = [
        {"field_id": "f1", "label": "PAN", "field_type": "pan", "required": True, "value": "BADPAN", "status": "Mapped"},
        {"field_id": "f2", "label": "Email", "field_type": "email", "required": True, "value": "ok@example.com", "status": "Mapped"},
        {"field_id": "f3", "label": "GSTIN", "field_type": "gstin", "required": True, "value": "33ABCDE1234F1Z5", "status": "Mapped"},
        {"field_id": "f4", "label": "Turnover", "field_type": "currency_inr", "required": True, "value": "80,00,000", "status": "Mapped"},
    ]
    res = form_assistant.validate_form_fields(fields, documents=[], today=date(2026, 12, 28))
    assert res["valid"] is False
    assert res["summary"]["completion_pct"] == 100.0
    assert len(res["errors"]) == 1
    assert res["errors"][0]["label"] == "PAN"


def test_session_approval_gate_and_exports(isolated_data_dir: Path) -> None:
    fields = [
        {"field_id": "f1", "label": "Bidder Name", "section": "Company Details", "page": 1, "field_type": "text", "required": True, "value": "Sample Tech Pvt Ltd", "status": "Mapped", "source": "company.json", "source_ref": "company.json → name", "confidence": "High"},
        {"field_id": "f2", "label": "PAN", "section": "Registration and Certifications", "page": 1, "field_type": "pan", "required": True, "value": "", "status": "Information Required", "source": "none", "source_ref": "Not found", "confidence": "Low"},
    ]
    session = form_assistant.create_form_session(
        {"url": "https://tntenders.gov.in/nicgep/app?sp=9", "title": "Web Portal"},
        fields,
        form_filename="application_form.pdf",
    )
    assert "DRAFT — NOT APPROVED" in form_assistant.export_entry_sheet_markdown(session)

    with pytest.raises(ValueError, match="validation error"):
        form_assistant.approve_form_session(session["id"], "Director")

    fields[1]["value"] = "ABCDE1234F"
    fields[1]["status"] = "Approved"
    fields[1]["source"] = "manual"
    updated = form_assistant.update_form_session_fields(session["id"], fields)
    assert updated["validation"]["valid"] is True

    approved = form_assistant.approve_form_session(session["id"], "Director")
    assert approved["approved_by"] == "Director"
    md = form_assistant.export_entry_sheet_markdown(approved)
    csv_out = form_assistant.export_entry_sheet_csv(approved)
    assert "APPROVED by Director" in md
    assert "ABCDE1234F" in csv_out
    assert "Director" in csv_out
