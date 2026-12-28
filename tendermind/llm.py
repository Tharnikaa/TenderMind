"""Gemini LLM wrapper with JSON mode and fallback parsing."""

from __future__ import annotations

import json
import os
import re
from typing import Any

from google import genai
from google.genai import types

DEFAULT_MODEL = "gemini-3.5-flash-lite"


def _get_client() -> genai.Client:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")
    return genai.Client(api_key=api_key)


def ask_llm(
    prompt: str,
    json_mode: bool = False,
    model: str = DEFAULT_MODEL,
) -> str:
    """Send a prompt to Gemini and return the response text."""
    client = _get_client()
    config = (
        types.GenerateContentConfig(response_mime_type="application/json")
        if json_mode
        else None
    )
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=config,
    )
    return (response.text or "").strip()


def parse_json_response(raw_text: str) -> Any:
    """Parse JSON from LLM output, stripping markdown fences or surrounding prose."""
    text = raw_text.strip()
    if not text:
        raise ValueError("Empty response from LLM.")

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Strip ```json ... ``` or ``` ... ``` fences
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fenced:
        candidate = fenced.group(1).strip()
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            text = candidate

    # Fallback: locate the outermost JSON array or object
    for open_ch, close_ch in (("[", "]"), ("{", "}")):
        start = text.find(open_ch)
        end = text.rfind(close_ch)
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                continue

    raise ValueError(f"Could not parse valid JSON from LLM response: {raw_text[:200]}")


def ask_llm_json(
    prompt: str,
    retries: int = 2,
    model: str = DEFAULT_MODEL,
) -> Any:
    """Call Gemini in JSON mode and parse the response, retrying on invalid JSON."""
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        suffix = "" if attempt == 0 else "\n\nReturn ONLY valid JSON with no extra text."
        raw = ask_llm(prompt + suffix, json_mode=True, model=model)
        try:
            return parse_json_response(raw)
        except ValueError as exc:
            last_error = exc
    raise ValueError(f"Failed to get valid JSON after {retries + 1} attempts: {last_error}")
