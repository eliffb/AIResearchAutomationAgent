"""Helpers for parsing LLM JSON output."""

import json


def parse_json_response(response: str) -> dict:
    """Parse JSON from an LLM reply, tolerating code fences or surrounding prose."""
    text = response.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1] if "\n" in text else text[3:]
        text = text.removesuffix("```").strip()
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end != -1:
        text = text[start : end + 1]
    return json.loads(text)
