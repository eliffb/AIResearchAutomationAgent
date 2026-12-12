"""Intervals, judge agreement, repeats and the independent judge, all offline."""

import json

import pytest

from eval.agent_eval import aggregate, evaluate_question, judge_claims, run_agent_eval
from eval.run_eval import render_markdown
from eval.stats import agreement_and_kappa, bootstrap_ci, sd_within
from src.core.anthropic_client import AnthropicJudge, JudgeRefused
from src.core.orchestrator import Orchestrator
from tests.fakes import OVERVIEW_JSON, FakeLLM, make_registry

QUESTION = {"id": "t-1", "mode": "overview", "topic": "Python", "expected_facts": [["summary"]]}


def test_bootstrap_ci_brackets_the_mean_and_is_deterministic():
    values = [0.8, 0.9, 1.0, 0.7, 0.95, 0.85]
    mean, low, high = bootstrap_ci(values)
    assert low <= mean <= high and 0.7 <= low and high <= 1.0
    assert bootstrap_ci(values) == (mean, low, high)  # seeded
    assert bootstrap_ci([0.5]) is None and bootstrap_ci([0.5, 0.6, 0.7, 0.8]) is None  # too few questions


def test_kappa_corrects_for_chance():
    both_yes = agreement_and_kappa([True] * 5, [True] * 5)
    assert both_yes == (1.0, None)  # undefined when chance agreement is already 100%
    agree, kappa = agreement_and_kappa([True, True, False, False], [True, True, False, False])
    assert (agree, kappa) == (1.0, 1.0)
    agree, kappa = agreement_and_kappa([True, False, True, False], [False, True, False, True])
    assert agree == 0.0 and kappa == -1.0
    # 90% raw agreement is only moderate once chance is removed when one answer dominates
    a = [True] * 9 + [False]
    b = [True] * 8 + [False, True]
    agree, kappa = agreement_and_kappa(a, b)
    assert agree == 0.8 and kappa < 0.3
    assert agreement_and_kappa([True], [True, False]) is None


def test_sd_within_ignores_single_runs():
    assert sd_within([[0.5], [0.9]]) is None
    assert sd_within([[0.5, 0.7], [0.9]]) == pytest.approx(0.1414, abs=1e-3)


def test_judge_claims_missing_verdict_counts_as_unsupported_and_fences_are_ok():
    claims = [{"text": "a", "source_ids": [1]}, {"text": "b", "source_ids": [1]}]

    class Llm:
        def generate(self, prompt, json_mode=False):
            return '```json\n{"verdicts": [{"i": 0, "supported": true}]}\n```'

    assert judge_claims(Llm(), claims, {1: "text"}) == [True, False]
    assert judge_claims(Llm(), [], {}) is None


class FakeMessages:
    def __init__(self, text, stop_reason="end_turn"):
        self.text, self.stop_reason, self.calls = text, stop_reason, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        from types import SimpleNamespace as NS

        return NS(
            content=[NS(type="text", text=self.text)], stop_reason=self.stop_reason,
            usage=NS(input_tokens=1000, output_tokens=100), model="claude-sonnet-5-5",
        )


class FakeAnthropic:
    def __init__(self, text, stop_reason="end_turn"):
        self.messages = FakeMessages(text, stop_reason)


def test_anthropic_judge_request_shape_and_cost():
    client = FakeAnthropic('{"verdicts": []}')
    judge = AnthropicJudge("claude-sonnet-5-5", client=client)
    assert judge.generate("hi", json_mode=True) == '{"verdicts": []}'
    call = client.messages.calls[0]
    assert call["model"] == "claude-sonnet-5-5" and call["output_config"] == {"effort": "low"}
    assert not {"temperature", "top_p", "top_k", "thinking"} & set(call)  # rejected on this model
    assert judge.total_tokens == 1100 and judge.cost_usd == pytest.approx(0.003)
    assert judge.served_by == {"claude-sonnet-5-5"}


def test_anthropic_judge_refusal_raises():
    judge = AnthropicJudge("claude-sonnet-5-5", client=FakeAnthropic("", "refusal"))
    with pytest.raises(JudgeRefused):
        judge.generate("x")


def test_independent_judge_is_compared_claim_by_claim():
    own = json.dumps({"verdicts": [{"i": 0, "supported": True}, {"i": 1, "supported": False}]})
    llm = FakeLLM(replies=[json.dumps(OVERVIEW_JSON), own])
    orc = Orchestrator(llm_client=llm, tools=make_registry())
    other = json.dumps({"verdicts": [{"i": 0, "supported": True}, {"i": 1, "supported": True}]})
    indep = AnthropicJudge("claude-sonnet-5-5", client=FakeAnthropic(other))

    row = evaluate_question(orc, QUESTION, judge="own", indep=indep)

    assert row["own_verdicts"] == [True, False] and row["indep_verdicts"] == [True, True]
    assert row["faithfulness"] == 0.5 and row["indep_faithfulness"] == 1.0
    summary = aggregate([row])
    assert summary["judge_claims_compared"] == 2 and summary["judge_agreement"] == 0.5
    assert summary["indep_faithfulness"] == 1.0


def test_repeats_give_intervals_and_markdown(monkeypatch):
    import eval.agent_eval as ae

    questions = [dict(QUESTION, id=f"q{i}") for i in range(5)]
    monkeypatch.setattr(ae, "load_dataset", lambda: questions)
    monkeypatch.setattr(ae, "Orchestrator", lambda: Orchestrator(llm_client=FakeLLM(), tools=make_registry()))
    monkeypatch.setattr(ae, "CACHE_DIR", ae.CACHE_DIR.parent / ".cache-test-repeats")

    result = run_agent_eval(judge="none", use_cache=False, sleep_s=0, repeats=2)
    s = result["summary"]

    assert (s["questions"], s["runs"], s["repeats"], s["runs_planned"]) == (5, 10, 2, 10)
    assert [r["repeat"] for r in result["rows"]] == [0] * 5 + [1] * 5  # complete passes first
    assert s["intervals"]["citation_rate"]["low"] <= s["avg_citation_rate"] <= s["intervals"]["citation_rate"]["high"]
    text = render_markdown({"agent": result, "model": "m", "planner": "llm"})
    assert "5 x 2 = 10 runs" in text and "95% CI" in text
