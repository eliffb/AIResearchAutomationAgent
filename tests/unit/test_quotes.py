"""Quote grounding: a claim's quote must occur word for word in a cited source."""

import json

import pytest

from src.agents.analysis import AnalysisAgent
from src.core.config import get_settings
from src.schemas import Claim, OverviewAnalysis, Source, ValidationReport, check_quotes
from src.schemas.analysis import quote_in_source
from tests.fakes import FakeLLM

SNIPPET = (
    "Python is a high-level, interpreted programming language created by Guido van "
    "Rossum and first released in 1991.  It emphasizes   readability."
)


@pytest.mark.parametrize(
    "quote, expected",
    [
        ("created by Guido van Rossum and first released in 1991", True),
        ("CREATED BY GUIDO VAN ROSSUM", True),  # case
        ("It emphasizes readability", True),  # whitespace
        ("interpreted programming language ... first released in 1991", True),  # ellipsis
        ("Python was created by Linus Torvalds", False),  # invented
        ("created by Guido van Rossum ... in 1995", False),  # one piece is wrong
        ("the", False),  # too short to prove anything
        ("high-level ... 1991", False),  # pieces under 12 characters prove nothing
        ("", False),
        ("...", False),
    ],
)
def test_quote_in_source(quote, expected):
    assert quote_in_source(quote, [SNIPPET]) is expected


def test_quote_must_come_from_a_cited_source_not_any_source():
    other = "Rust is a systems programming language focused on safety and speed."
    assert quote_in_source("focused on safety and speed", [other])
    assert not quote_in_source("focused on safety and speed", [SNIPPET])


def _analysis():
    return OverviewAnalysis(
        summary="s",
        key_points=[
            Claim(text="ok", source_ids=[1], quote="first released in 1991"),
            Claim(text="invented quote", source_ids=[1], quote="was written in Rust last year"),
            Claim(text="no quote", source_ids=[1]),
        ],
        pros=[],
        cons=[],
    )


SOURCES = [Source(id=1, title="t", url="https://x.org", snippet=SNIPPET)]


def test_report_policy_marks_but_keeps_everything():
    report = ValidationReport(claims_kept=3)
    out = check_quotes(_analysis(), SOURCES, report, "report")
    assert [c.quote_ok for c in out.key_points] == [True, False, False]
    assert (report.quotes_checked, report.quotes_verified, report.quotes_missing) == (3, 1, 1)
    assert report.quote_support_rate == pytest.approx(1 / 3)
    assert report.claims_dropped_bad_quote == 0 and len(out.key_points) == 3


def test_drop_policy_removes_unverifiable_claims():
    report = ValidationReport(claims_kept=3)
    out = check_quotes(_analysis(), SOURCES, report, "drop")
    assert [c.text for c in out.key_points] == ["ok"]
    assert report.claims_dropped_bad_quote == 2 and report.claims_kept == 1


def test_drop_policy_never_empties_the_answer():
    """If NO quote verifies the model ignored the instruction: report, do not delete."""
    analysis = OverviewAnalysis(
        summary="s", key_points=[Claim(text="a", source_ids=[1]), Claim(text="b", source_ids=[1])],
        pros=[], cons=[],
    )
    report = ValidationReport(claims_kept=2)
    out = check_quotes(analysis, SOURCES, report, "drop")
    assert len(out.key_points) == 2 and report.claims_dropped_bad_quote == 0
    assert report.quote_support_rate == 0.0


def test_prompt_asks_for_quotes_unless_off(monkeypatch):
    agent = AnalysisAgent(llm_client=FakeLLM())
    monkeypatch.setenv("QUOTE_POLICY", "report")
    get_settings.cache_clear()
    assert '"quote"' in agent._build_overview_prompt(SOURCES, "Python", "short")
    monkeypatch.setenv("QUOTE_POLICY", "off")
    get_settings.cache_clear()
    assert '"quote"' not in agent._build_overview_prompt(SOURCES, "Python", "short")


def test_end_to_end_run_reports_quote_support(monkeypatch):
    monkeypatch.setenv("QUOTE_POLICY", "drop")
    get_settings.cache_clear()
    reply = {
        "summary": "A summary.",
        "key_points": [
            {"text": "Released in 1991.", "source_ids": [1], "quote": "first released in 1991"},
            {"text": "Made up.", "source_ids": [1], "quote": "invented by aliens in 2020"},
        ],
        "pros": [{"text": "Readable.", "source_ids": [1], "quote": "It emphasizes readability"}],
        "cons": [],
    }
    agent = AnalysisAgent(llm_client=FakeLLM(replies=[json.dumps(reply)]))
    result = agent.run(
        mode="overview",
        search_results={"results": [{"title": "t", "url": "https://x.org", "snippet": SNIPPET}]},
        topic="Python", depth="short",
    )
    assert result.success
    v = result.data["validation"]
    assert v["quote_support_rate"] == pytest.approx(2 / 3)
    assert v["claims_dropped_bad_quote"] == 1
    assert result.data["key_points"] == ["Released in 1991. [1]"]
