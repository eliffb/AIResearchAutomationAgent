"""
Pre-generated example reports for the public demo.

They cost nothing to serve, so the demo still shows what the agent produces when
a visitor's daily limit or the global daily budget is used up. Files live in
``samples/`` (committed); ``reports/`` is cleaned up automatically and cannot
hold them. Only ids listed in ``samples/index.json`` can be requested.
"""

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException

from src.core.html_utils import render_report_html

SAMPLES_DIR = Path(__file__).resolve().parents[2] / "samples"

router = APIRouter()


def _index() -> list[dict]:
    try:
        return json.loads((SAMPLES_DIR / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


@router.get("/samples")
def list_samples() -> list[dict]:
    """Example questions with ready reports (no LLM or search call)."""
    return [
        {k: v for k, v in entry.items() if k != "file"}
        for entry in _index()
    ]


@router.get("/samples/{sample_id}")
def get_sample(sample_id: str) -> dict:
    entry = next((e for e in _index() if e.get("id") == sample_id), None)
    if entry is None:  # only listed ids: the id is never used as a path
        raise HTTPException(status_code=404, detail="Sample not found")
    try:
        markdown_text = (SAMPLES_DIR / entry["file"]).read_text(encoding="utf-8")
    except OSError:
        raise HTTPException(status_code=404, detail="Sample not found")
    result = {k: v for k, v in entry.items() if k not in {"file", "id", "title"}}
    return {
        **result,
        "status": "success",
        "sample": True,
        "report_html": render_report_html(markdown_text, entry["title"]),
    }
