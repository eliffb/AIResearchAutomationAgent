"""Guardrails: prompt-injection checks, PII masking and pipeline helpers."""

from src.guardrails.injection import check_user_input, sanitize_results, scan
from src.guardrails.injection_llm import classify_injection, drop_injected
from src.guardrails.pii import mask_pii, mask_pii_deep
from src.guardrails.stats import stats

__all__ = [
    "check_user_input",
    "sanitize_results",
    "scan",
    "classify_injection",
    "drop_injected",
    "mask_pii",
    "mask_pii_deep",
    "stats",
    "guard_search_results",
]


def guard_search_results(search_results: dict, llm=None) -> tuple[dict, int]:
    """
    Apply tool-output guardrails to ``WebSearchAgent`` data (overview or compare shape):
    drop injected sources and mask PII in titles/snippets.

    With ``llm`` (and INJECTION_LLM_CHECK on) the sources the regex rules let through are
    also read by an LLM classifier (one call per result list).

    Returns (clean_results, dropped_count).
    """
    from src.core.config import get_settings

    use_llm = llm is not None and get_settings().injection_llm_check
    dropped_total = 0
    cleaned: dict = {}
    for key, value in search_results.items():
        if isinstance(value, list):
            items, dropped = sanitize_results(value)
            if use_llm:
                items, dropped_llm = drop_injected(llm, items)
                dropped += dropped_llm
            dropped_total += dropped
            cleaned[key] = [mask_pii_deep(i) for i in items]
        else:
            cleaned[key] = value
    return cleaned, dropped_total
