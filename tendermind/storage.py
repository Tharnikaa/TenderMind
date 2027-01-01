"""Atomic JSON storage helpers for TenderMind data files."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"


IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now_ist_iso() -> str:
    """Return the current timestamp in IST (+05:30) as an ISO-8601 string."""
    return datetime.now(IST).isoformat()


def _load_env_files() -> None:
    """Populate os.environ from .env files in tendermind/ or repo root if unset."""
    root = Path(__file__).resolve().parent
    for env_path in (root / ".env", root.parent / ".env"):
        if not env_path.is_file():
            continue
        for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and value:
                os.environ.setdefault(key, value)


_load_env_files()

DEFAULT_FILES: dict[str, Any] = {
    "company.json": {},
    "seen.json": {},
    "results.json": [],
    "watchlist.json": [],
    "dates.json": {},
    "alerts.json": [],
    "applications.json": [],
    "documents.json": [],
    "form_sessions.json": [],
}


def _default_for(filename: str, default: Any = None) -> Any:
    if default is not None:
        return copy.deepcopy(default)
    if filename in DEFAULT_FILES:
        return copy.deepcopy(DEFAULT_FILES[filename])
    return {}


def get_data_path(filename: str) -> Path:
    """Return the absolute path for a file inside the data directory."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR / filename


def load_json(filename: str, default: Any = None) -> Any:
    """Load JSON from data/<filename>, creating it with defaults if missing."""
    path = get_data_path(filename)
    if not path.exists():
        initial = _default_for(filename, default)
        save_json(filename, initial)
        return initial

    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return _default_for(filename, default)
    return json.loads(raw)


def save_json(filename: str, data: Any) -> Path:
    """Atomically write JSON to data/<filename> using a temp file and os.replace."""
    path = get_data_path(filename)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.stem}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            json.dump(data, tmp, indent=2, ensure_ascii=False)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, path)
        return path
    except Exception:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def upsert_result(tender_entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Insert or update a tender entry in results.json keyed by url."""
    results: list[dict[str, Any]] = load_json("results.json", [])
    url = tender_entry.get("url")
    for idx, existing in enumerate(results):
        if existing.get("url") == url:
            results[idx] = tender_entry
            save_json("results.json", results)
            return results
    results.append(tender_entry)
    save_json("results.json", results)
    return results


def append_alert(
    url: str,
    alert_type: str,
    message: str,
    *,
    pdf_url: str = "",
    site_url: str = "",
) -> dict[str, Any]:
    """Append a timestamped alert to alerts.json and return it."""
    alerts: list[dict[str, Any]] = load_json("alerts.json", [])
    alert: dict[str, Any] = {
        "url": url,
        "type": alert_type,
        "message": message,
        "timestamp": now_ist_iso(),
    }
    if pdf_url:
        alert["pdf_url"] = pdf_url
    if site_url:
        alert["site_url"] = site_url
    alerts.append(alert)
    save_json("alerts.json", alerts)
    return alert


def load_applications() -> list[dict[str, Any]]:
    """Load tracked application records from applications.json."""
    return load_json("applications.json", [])


def get_application_by_url(tender_url: str) -> dict[str, Any] | None:
    """Return the tracked application matching tender_url, if any."""
    target = str(tender_url or "").strip()
    if not target:
        return None
    for app in load_applications():
        if str(app.get("tender_url", "")).strip() == target:
            return app
    return None


def get_application_by_id(application_id: str) -> dict[str, Any] | None:
    """Return the tracked application matching id, if any."""
    target = str(application_id or "").strip()
    if not target:
        return None
    for app in load_applications():
        if str(app.get("id", "")).strip() == target:
            return app
    return None


def upsert_application(application_entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Insert or update an application record in applications.json keyed by id or tender_url."""
    applications: list[dict[str, Any]] = load_applications()
    entry_id = str(application_entry.get("id", "")).strip()
    entry_url = str(application_entry.get("tender_url", "")).strip()

    for idx, existing in enumerate(applications):
        existing_id = str(existing.get("id", "")).strip()
        existing_url = str(existing.get("tender_url", "")).strip()
        if (entry_id and existing_id == entry_id) or (
            entry_url and existing_url == entry_url
        ):
            applications[idx] = application_entry
            save_json("applications.json", applications)
            return applications

    applications.append(application_entry)
    save_json("applications.json", applications)
    return applications


def get_documents_dir() -> Path:
    """Return the local directory storing uploaded supporting company documents."""
    docs_dir = DATA_DIR / "documents"
    docs_dir.mkdir(parents=True, exist_ok=True)
    return docs_dir


def load_documents() -> list[dict[str, Any]]:
    """Load supporting document metadata from documents.json."""
    return load_json("documents.json", [])


def upsert_document(doc_entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Insert or update a document metadata record keyed by id."""
    documents: list[dict[str, Any]] = load_documents()
    entry_id = str(doc_entry.get("id", "")).strip()
    for idx, existing in enumerate(documents):
        if entry_id and str(existing.get("id", "")).strip() == entry_id:
            documents[idx] = doc_entry
            save_json("documents.json", documents)
            return documents
    documents.append(doc_entry)
    save_json("documents.json", documents)
    return documents


def load_form_sessions() -> list[dict[str, Any]]:
    """Load saved application form-filling sessions from form_sessions.json."""
    return load_json("form_sessions.json", [])


def get_form_session_by_id(session_id: str) -> dict[str, Any] | None:
    """Return the form session matching id, if any."""
    target = str(session_id or "").strip()
    if not target:
        return None
    for session in load_form_sessions():
        if str(session.get("id", "")).strip() == target:
            return session
    return None


def get_form_session_by_url(tender_url: str) -> dict[str, Any] | None:
    """Return the latest form session matching tender_url, if any."""
    target = str(tender_url or "").strip()
    if not target:
        return None
    matches = [
        s for s in load_form_sessions() if str(s.get("tender_url", "")).strip() == target
    ]
    return matches[-1] if matches else None


def upsert_form_session(session_entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Insert or update a form-filling session keyed by id."""
    sessions: list[dict[str, Any]] = load_form_sessions()
    entry_id = str(session_entry.get("id", "")).strip()
    for idx, existing in enumerate(sessions):
        if entry_id and str(existing.get("id", "")).strip() == entry_id:
            sessions[idx] = session_entry
            save_json("form_sessions.json", sessions)
            return sessions
    sessions.append(session_entry)
    save_json("form_sessions.json", sessions)
    return sessions
