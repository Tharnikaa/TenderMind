"""Tests for structured Company Profile schema, persistence, and form mapping."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

TENDERMIND_DIR = Path(__file__).resolve().parent.parent / "tendermind"
if str(TENDERMIND_DIR) not in sys.path:
    sys.path.insert(0, str(TENDERMIND_DIR))

import company_profile  # noqa: E402
import form_assistant  # noqa: E402
import storage  # noqa: E402


@pytest.fixture
def temp_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    return tmp_path


def test_normalize_and_sync_company_profile() -> None:
    raw = {
        "name": "Apex Infra Pvt Ltd",
        "business_constitution": "Private Limited",
        "year_of_establishment": 2016,
        "pan": "abcde1234f",
        "gstin": "33abcde1234f1z5",
        "registered_address": "12 Anna Salai, Chennai",
        "business_category": ["Civil & Infrastructure Works", "Electrical & Mechanical"],
        "govt_contractor_registration": {"registered": True, "details": "Class I PWD"},
        "turnover_2023_24": 15000000,
        "turnover_2024_25": 22000000,
        "turnover_2025_26": 30000000,
        "pat_last_5_years": {
            "FY 2021-22": 500000,
            "FY 2022-23": 750000,
            "FY 2023-24": 1200000,
            "FY 2024-25": 1800000,
            "FY 2025-26": 2500000,
        },
        "solvency_amount": 10000000,
        "max_annual_turnover_works_7yr": 32000000,
        "existing_project_commitments": 5000000,
    }
    synced = company_profile.sync_legacy_company_fields(raw, current_year=2026)

    assert synced["pan"] == "ABCDE1234F"
    assert synced["gstin"] == "33ABCDE1234F1Z5"
    assert synced["address"] == "12 Anna Salai, Chennai"
    assert synced["experience_years"] == 10
    assert synced["turnover"] == 30000000
    assert synced["business"] == "Civil & Infrastructure Works, Electrical & Mechanical"
    assert synced["pat_last_5_years"]["FY 2025-26"] == 2500000.0


def test_previous_and_current_projects_crud(temp_data_dir: Path) -> None:
    company = company_profile.normalize_company_profile({"name": "Apex Infra"})
    comp_doc = company_profile.save_profile_pdf_to_vault(
        "completion.pdf",
        b"%PDF-1.4 dummy",
        label="Completion Certificate - Bridge",
        doc_type="Experience Certificate",
    )
    perf_doc = company_profile.save_profile_pdf_to_vault(
        "performance.pdf",
        b"%PDF-1.4 dummy",
        label="Performance Certificate - Bridge",
        doc_type="Performance Certificate",
    )

    company = company_profile.add_previous_project(
        company,
        {
            "id": "prev-1",
            "project_name": "Flyover Construction",
            "client_name": "NHAI",
            "project_category": "Civil Works",
            "contract_value": 45000000,
            "completion_date": "2025-03-31",
            "project_status": "Completed",
            "completion_certificate_doc_id": comp_doc["id"],
            "completion_certificate_name": "completion.pdf",
            "performance_certificate_doc_id": perf_doc["id"],
            "performance_certificate_name": "performance.pdf",
        },
    )
    assert len(company["previous_projects"]) == 1
    assert any("Flyover Construction" in s for s in company["past_projects"])
    assert len(storage.load_documents()) == 2

    company = company_profile.add_current_project(
        company,
        {
            "id": "curr-1",
            "project_name": "Smart Grid Upgrade",
            "client_name": "TANGEDCO",
            "contract_value": 20000000,
            "remaining_work_value": 8500000,
            "expected_completion_date": "2027-09-30",
        },
    )
    assert len(company["current_projects"]) == 1
    assert company["current_projects"][0]["remaining_work_value"] == 8500000.0

    company = company_profile.remove_previous_project(company, "prev-1")
    company = company_profile.remove_current_project(company, "curr-1")
    assert company["previous_projects"] == []
    assert company["current_projects"] == []


def test_compliance_documents_checklist_and_persistence(temp_data_dir: Path) -> None:
    company = company_profile.normalize_company_profile({"name": "Apex Infra"})
    assert len(company_profile.COMPLIANCE_DOCUMENT_ITEMS) == 12
    assert company_profile.get_compliance_completion_counts(company) == (0, 12)

    doc = company_profile.save_profile_pdf_to_vault(
        "pan_card.pdf",
        b"%PDF-1.4 pan",
        label="PAN card",
        doc_type="PAN",
    )
    company = company_profile.attach_compliance_document(company, "pan_card", doc)
    saved = company_profile.persist_company_profile(company)

    assert company_profile.get_compliance_completion_counts(saved) == (1, 12)
    loaded = storage.load_json("company.json", {})
    assert loaded["compliance_documents"]["pan_card"]["file_name"] == "pan_card.pdf"


def test_form_assistant_maps_new_company_profile_fields() -> None:
    company = {
        "name": "Apex Infra Pvt Ltd",
        "business_constitution": "Private Limited",
        "year_of_establishment": 2016,
        "pan": "ABCDE1234F",
        "gstin": "33ABCDE1234F1Z5",
        "registered_address": "12 Anna Salai, Chennai",
        "solvency_amount": 10000000,
    }
    fields = [
        {"field_id": "f1", "label": "PAN Number", "section": "Registration and Certifications", "page": 1, "field_type": "pan", "required": True},
        {"field_id": "f2", "label": "GSTIN", "section": "Registration and Certifications", "page": 1, "field_type": "gstin", "required": True},
        {"field_id": "f3", "label": "Business Constitution", "section": "Company Details", "page": 1, "field_type": "dropdown", "required": True},
        {"field_id": "f4", "label": "Year of Establishment", "section": "Company Details", "page": 1, "field_type": "number", "required": True},
        {"field_id": "f5", "label": "Registered Address", "section": "Company Details", "page": 1, "field_type": "textarea", "required": True},
        {"field_id": "f6", "label": "Solvency Amount", "section": "Financial Details", "page": 1, "field_type": "currency_inr", "required": True},
    ]
    mapped = form_assistant.map_fields_to_company(fields, company=company, documents=[], use_llm=False)
    by_id = {f["field_id"]: f for f in mapped}
    assert by_id["f1"]["value"] == "ABCDE1234F"
    assert by_id["f2"]["value"] == "33ABCDE1234F1Z5"
    assert by_id["f3"]["value"] == "Private Limited"
    assert by_id["f4"]["value"] == "2016"
    assert by_id["f5"]["value"] == "12 Anna Salai, Chennai"
    assert by_id["f6"]["value"] == "10000000"


def test_persist_company_profile_re_evaluates_existing_results(temp_data_dir: Path) -> None:
    import match

    storage.save_json(
        "results.json",
        [
            {
                "url": "https://tntenders.gov.in/tender/1",
                "title": "Road Widening Tender",
                "report": [
                    {
                        "type": "turnover",
                        "value": 20000000,
                        "text": "Minimum annual turnover of Rs. 2 Cr",
                        "mandatory": True,
                        "verified": True,
                        "status": "Not satisfied",
                    },
                    {
                        "type": "experience",
                        "value": 5,
                        "text": "Minimum 5 years of experience",
                        "mandatory": True,
                        "verified": True,
                        "status": "Not satisfied",
                    },
                ],
            }
        ],
    )

    company = company_profile.normalize_company_profile(
        {
            "name": "Apex Infra Pvt Ltd",
            "year_of_establishment": 2016,
            "turnover_2025_26": 30000000,
        }
    )
    company_profile.persist_company_profile(company)

    updated_results = storage.load_json("results.json", [])
    assert len(updated_results) == 1
    statuses = [req["status"] for req in updated_results[0]["report"]]
    assert statuses == ["Satisfied", "Satisfied"]
    summary = match.score_report(updated_results[0]["report"])
    assert summary["score"] == 100.0
    assert summary["listed"] is True
