"""Guardrails: prompt-injection checks, PII masking and pipeline helpers."""

from src.guardrails.injection import check_user_input, sanitize_results, scan
from src.guardrails.pii import mask_pii, mask_pii_deep
from src.guardrails.stats import stats

__all__ = [
    "check_user_input",
    "sanitize_results",
    "scan",
    "mask_pii",
    "mask_pii_deep",
    "stats",
    "guard_search_results",
]


def guard_search_results(search_results: dict) -> tuple[dict, int]:
    """
    Apply tool-output guardrails to ``WebSearchAgent`` data (overview or compare shape):
    drop injected sources and mask PII in titles/snippets.

    Returns (clean_results, dropped_count).
    """
    dropped_total = 0
    cleaned: dict = {}
    for key, value in search_results.items():
        if isinstance(value, list):
            items, dropped = sanitize_results(value)
            dropped_total += dropped
            cleaned[key] = [mask_pii_deep(i) for i in items]
        else:
            cleaned[key] = value
    return cleaned, dropped_total
