"""
Structured output schemas for the analysis stage.

Every factual statement is a ``Claim`` that must cite at least one numbered
source. ``enforce_citations`` validates the citations against the real source
list and drops claims that are not grounded, so the report never contains an
unsupported statement presented as sourced.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable, Optional, TypeVar

from pydantic import BaseModel, Field


class Source(BaseModel):
    """A numbered source. ``id`` matches the [n] marker used in the report."""

    id: int = Field(ge=1)
    title: str = "Untitled"
    url: str
    # Used only to build the prompt; never serialized into API output.
    snippet: str = Field(default="", exclude=True)


class Claim(BaseModel):
    """A single statement plus the ids of the sources that support it."""

    text: str = Field(min_length=1)
    source_ids: list[int] = Field(default_factory=list)
    # A passage the model says it copied word for word from a cited source. It is
    # checked mechanically (see check_quotes), so a claim can be traced to real text.
    quote: str = ""
    # Result of that check: True/False, None while unchecked.
    quote_ok: Optional[bool] = None


class OverviewAnalysis(BaseModel):
    summary: str = Field(min_length=1)
    key_points: list[Claim]
    pros: list[Claim]
    cons: list[Claim]


class ItemAnalysis(BaseModel):
    summary: str = Field(min_length=1)
    strengths: list[Claim]
    weaknesses: list[Claim]


class Comparison(BaseModel):
    item_a: ItemAnalysis
    item_b: ItemAnalysis


class CompareAnalysis(BaseModel):
    overview: str = Field(min_length=1)
    comparison: Comparison
    key_differences: list[Claim]
    use_case_recommendations: list[Claim]


class ValidationReport(BaseModel):
    """Citation-check statistics, also used as an eval metric."""

    claims_total: int = 0
    claims_kept: int = 0
    claims_dropped_no_source: int = 0
    invalid_source_ids_removed: int = 0
    # Claim verification (second LLM pass checking each claim against its cited sources)
    verification: str = "off"  # "off" | "ok" | "skipped" (verifier failed, claims kept)
    claims_verified: int = 0
    claims_dropped_unsupported: int = 0
    sentences_verified: int = 0  # summary/overview sentences checked against all sources
    sentences_dropped_unsupported: int = 0
    # Quote grounding (deterministic: the quote must occur in a cited source's text)
    quote_policy: str = "off"  # "off" | "report" | "drop"
    quotes_checked: int = 0
    quotes_verified: int = 0
    quotes_missing: int = 0  # claims that came without any quote
    claims_dropped_bad_quote: int = 0

    @property
    def quote_support_rate(self) -> Optional[float]:
        """Share of checked claims whose quote was found verbatim in a cited source."""
        return self.quotes_verified / self.quotes_checked if self.quotes_checked else None

    @property
    def citation_rate(self) -> float:
        """Share of claims that survived with at least one valid citation."""
        return self.claims_kept / self.claims_total if self.claims_total else 0.0


M = TypeVar("M", bound=BaseModel)


def _clean_claims(
    claims: Iterable[Claim], valid_ids: set[int], report: ValidationReport
) -> list[Claim]:
    kept: list[Claim] = []
    for claim in claims:
        report.claims_total += 1
        ids = list(dict.fromkeys(claim.source_ids))  # de-dupe, keep order
        good = [i for i in ids if i in valid_ids]
        report.invalid_source_ids_removed += len(ids) - len(good)
        if not good:
            report.claims_dropped_no_source += 1
            continue
        report.claims_kept += 1
        kept.append(claim.model_copy(update={"text": claim.text.strip(), "source_ids": good}))
    return kept


def enforce_citations(analysis: M, valid_ids: set[int]) -> tuple[M, ValidationReport]:
    """
    Return a copy of ``analysis`` where every Claim cites only existing sources
    and ungrounded claims are removed, plus statistics about what was removed.
    """
    report = ValidationReport()

    def walk(model: BaseModel) -> BaseModel:
        updates = {}
        for name in type(model).model_fields:
            value = getattr(model, name)
            if isinstance(value, list) and value and isinstance(value[0], Claim):
                updates[name] = _clean_claims(value, valid_ids, report)
            elif isinstance(value, BaseModel):
                updates[name] = walk(value)
        return model.model_copy(update=updates)

    return walk(analysis), report  # type: ignore[return-value]


def _walk_claim_lists(model: BaseModel, fn) -> BaseModel:
    """Copy of ``model`` with ``fn(list[Claim]) -> list[Claim]`` applied to every claim list."""
    updates = {}
    for name in type(model).model_fields:
        value = getattr(model, name)
        if isinstance(value, list) and value and isinstance(value[0], Claim):
            updates[name] = fn(value)
        elif isinstance(value, BaseModel):
            updates[name] = _walk_claim_lists(value, fn)
    return model.model_copy(update=updates)


def iter_claims(model: BaseModel) -> list[Claim]:
    """All claims of an analysis in a deterministic order."""
    found: list[Claim] = []
    _walk_claim_lists(model, lambda claims: found.extend(claims) or claims)
    return found


def filter_claims(analysis: M, keep) -> M:
    """Copy of ``analysis`` keeping only claims for which ``keep(claim)`` is true."""
    return _walk_claim_lists(analysis, lambda claims: [c for c in claims if keep(c)])  # type: ignore[return-value]


def render_claim(claim: Claim) -> str:
    """Render a claim as text with trailing citation markers, e.g. ``... [1][3]``."""
    marks = "".join(f"[{i}]" for i in claim.source_ids)
    return f"{claim.text} {marks}".strip()


# --------------------------------------------------------------- quote grounding

_QUOTE_MARKS = dict.fromkeys(map(ord, "\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f`\u00b4"), "'")
_ELLIPSIS = re.compile(r"\u2026|\.{3}")
MIN_FRAGMENT_CHARS = 12  # shorter pieces match by chance and prove nothing


def _norm(text: str) -> str:
    """Compare text, not typography: Unicode compatibility form, case, quotes, spaces."""
    text = unicodedata.normalize("NFKC", text).casefold().translate(_QUOTE_MARKS)
    return re.sub(r"\s+", " ", text).strip(" \"'")


def quote_in_source(quote: str, source_texts: Iterable[str]) -> bool:
    """True if every piece of ``quote`` (split at "...") occurs in one same source text.

    The pieces must be at least MIN_FRAGMENT_CHARS long, so a quote that is only
    "the", or only dots, is never accepted.
    """
    pieces = [_norm(p) for p in _ELLIPSIS.split(quote)]
    pieces = [p for p in pieces if p]
    if not pieces or any(len(p) < MIN_FRAGMENT_CHARS for p in pieces):
        return False
    return any(all(p in _norm(text) for p in pieces) for text in source_texts)


def check_quotes(
    analysis: M, sources: Iterable[Source], report: ValidationReport, policy: str = "report"
) -> M:
    """Mark every claim with ``quote_ok`` by looking its quote up in the cited sources.

    ``policy="drop"`` also removes claims whose quote cannot be found, unless that
    would remove every claim (a sign the model ignored the instruction rather than
    that every statement is invented: then nothing is dropped and it is only reported).
    """
    texts = {s.id: s.snippet for s in sources}
    claims = iter_claims(analysis)
    verdicts = {
        id(c): quote_in_source(c.quote, [texts.get(i, "") for i in c.source_ids]) for c in claims
    }
    report.quote_policy = policy
    report.quotes_checked = len(claims)
    report.quotes_verified = sum(verdicts.values())
    report.quotes_missing = sum(1 for c in claims if not c.quote.strip())
    drop = policy == "drop" and 0 < report.quotes_verified

    def apply(items: list[Claim]) -> list[Claim]:
        out = []
        for c in items:
            ok = verdicts[id(c)]
            if drop and not ok:
                report.claims_dropped_bad_quote += 1
                report.claims_kept = max(0, report.claims_kept - 1)
                continue
            out.append(c.model_copy(update={"quote_ok": ok}))
        return out

    return _walk_claim_lists(analysis, apply)  # type: ignore[return-value]
