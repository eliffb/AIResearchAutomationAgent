"""
Structured output schemas for the analysis stage.

Every factual statement is a ``Claim`` that must cite at least one numbered
source. ``enforce_citations`` validates the citations against the real source
list and drops claims that are not grounded, so the report never contains an
unsupported statement presented as sourced.
"""

from __future__ import annotations

from typing import Iterable, TypeVar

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
        kept.append(Claim(text=claim.text.strip(), source_ids=good))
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
