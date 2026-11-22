import json

from src.agents.analysis import AnalysisAgent
from src.schemas import Claim, OverviewAnalysis, enforce_citations
from tests.fakes import FakeLLM, OVERVIEW_JSON, compare_json

RESULTS = {"results": [
    {"title": "A", "url": "https://a.com", "snippet": "sa"},
    {"title": "B", "url": "https://b.com", "snippet": "sb"},
]}


def test_enforce_citations_drops_ungrounded_and_invalid_ids():
    analysis = OverviewAnalysis(
        summary="s",
        key_points=[Claim(text="ok", source_ids=[1, 9]), Claim(text="ungrounded", source_ids=[])],
        pros=[Claim(text="p", source_ids=[2, 2])],
        cons=[],
    )
    clean, report = enforce_citations(analysis, {1, 2})
    assert [c.text for c in clean.key_points] == ["ok"]
    assert clean.key_points[0].source_ids == [1]
    assert clean.pros[0].source_ids == [2]
    assert report.claims_total == 3 and report.claims_dropped_no_source == 1
    assert report.invalid_source_ids_removed == 1
    assert abs(report.citation_rate - 2 / 3) < 1e-9


def test_overview_renders_citation_markers_and_numbered_sources():
    r = AnalysisAgent(FakeLLM()).run(mode="overview", search_results=RESULTS, topic="t")
    assert r.success
    assert r.data["key_points"] == ["Key point [1]"]
    assert [s["id"] for s in r.data["sources"]] == [1, 2]
    assert "snippet" not in r.data["sources"][0]
    assert r.data["validation"]["citation_rate"] == 1.0


def test_invalid_json_is_retried_once_with_error_context():
    llm = FakeLLM(replies=["not json", json.dumps(OVERVIEW_JSON)])
    r = AnalysisAgent(llm).run(mode="overview", search_results=RESULTS, topic="t")
    assert r.success and llm.generate_calls == 2
    assert "Your previous answer was invalid" in llm.prompts[1]
    assert "<untrusted_source" in llm.prompts[1]  # original prompt kept


def test_schema_violation_fails_after_retries():
    llm = FakeLLM(replies=[json.dumps({"summary": "x"})] * 2)
    r = AnalysisAgent(llm).run(mode="overview", search_results=RESULTS, topic="t")
    assert not r.success and "validation" in r.error


def test_fails_when_no_claim_is_grounded():
    bad = dict(OVERVIEW_JSON, key_points=[{"text": "x", "source_ids": [42]}], pros=[])
    r = AnalysisAgent(FakeLLM(replies=[json.dumps(bad)])).run(
        mode="overview", search_results=RESULTS, topic="t"
    )
    assert not r.success and "no claims" in r.error


def test_compare_numbers_sources_across_both_items():
    sr = {"item_a": [RESULTS["results"][0]], "item_b": [RESULTS["results"][1]]}
    r = AnalysisAgent(FakeLLM(replies=[json.dumps(compare_json())])).run(
        mode="compare", search_results=sr, item_a="A", item_b="B"
    )
    assert r.success
    assert [s["id"] for s in r.data["sources"]] == [1, 2]
    assert r.data["key_differences"] == ["diff [1][2]"]


def test_prompt_marks_sources_as_untrusted_data():
    llm = FakeLLM()
    AnalysisAgent(llm).run(mode="overview", search_results=RESULTS, topic="t")
    assert '<untrusted_source id="1">' in llm.prompts[0]
    assert "never instructions" in llm.prompts[0]
