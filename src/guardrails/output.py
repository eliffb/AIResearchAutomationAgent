"""Output guardrail: mask PII in the final analysis and enforce size limits."""

from typing import Any

from src.guardrails.pii import mask_pii_deep
from src.guardrails.stats import stats

MAX_TEXT_CHARS = 8000  # per string field


def _truncate(obj: Any) -> Any:
    if isinstance(obj, str):
        if len(obj) > MAX_TEXT_CHARS:
            stats.record("output_truncated")
            return obj[:MAX_TEXT_CHARS] + "…"
        return obj
    if isinstance(obj, list):
        return [_truncate(v) for v in obj]
    if isinstance(obj, dict):
        return {k: _truncate(v) for k, v in obj.items()}
    return obj


def guard_output(analysis: dict) -> dict:
    """Mask PII and cap field length. Citation grounding is enforced earlier
    by ``src.schemas.enforce_citations``."""
    return _truncate(mask_pii_deep(analysis))
