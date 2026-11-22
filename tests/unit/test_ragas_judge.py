"""Ragas adapter data flow with fake metrics (real scoring needs an API key)."""

import json
from types import SimpleNamespace

import pytest

from eval.agent_eval import aggregate, evaluate_question
from eval.ragas_judge import RagasJudge
from eval.run_eval import render_markdown
from src.core.orchestrator import Orchestrator
from tests.fakes import OVERVIEW_JSON, FakeLLM, make_registry

QUESTION = {"id": "t-1", "mode": "overview", "topic": "Python", "expected_facts": [["summary"]]}


class FakeMetric:
    def __init__(self, value=None, error=None):
        self.value, self.error, self.calls = value, error, []

    async def ascore(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(value=self.value)


def make_orc(replies=None):
    return Orchestrator(llm_client=FakeLLM(replies=replies or [json.dumps(OVERVIEW_JSON)]), tools=make_registry())


def test_ragas_receives_question_answer_text_and_snippets():
    faith, rel = FakeMetric(0.8), FakeMetric(0.9)
    judge = RagasJudge(faith, rel)
    row = evaluate_question(make_orc(), QUESTION, "ragas", judge)

    assert row["ragas_faithfulness"] == 0.8 and row["ragas_answer_relevancy"] == 0.9
    call = faith.calls[0]
    assert call["user_input"] == "Python"
    assert "A summary." in call["response"] and "Key point" in call["response"]
    assert "[1]" not in call["response"] and "http" not in call["response"]  # no markers/URLs
    assert call["retrieved_contexts"] == ["Useful text."]
    assert rel.calls[0] == {"user_input": "Python", "response": call["response"]}
    assert "faithfulness" not in row  # own judge not requested


def test_both_judges_report_agreement():
    judge = RagasJudge(FakeMetric(0.5), FakeMetric(1.0))
    replies = [json.dumps(OVERVIEW_JSON), json.dumps({"verdicts": [{"i": 0, "supported": True}, {"i": 1, "supported": True}]})]
    row = evaluate_question(make_orc(replies), QUESTION, "both", judge)
    assert row["faithfulness"] == 1.0 and row["ragas_faithfulness"] == 0.5

    summary = aggregate([row])
    assert summary["judge_mean_abs_diff"] == 0.5
    assert summary["ragas_hallucination_rate"] == 0.5 and summary["hallucination_rate"] == 0.0
    md = render_markdown({"agent": {"summary": summary, "rows": [row]}})
    assert "Ragas faithfulness" in md and "Judge disagreement" in md


def test_one_failing_metric_does_not_lose_the_other():
    judge = RagasJudge(FakeMetric(error=RuntimeError("quota")), FakeMetric(0.7))
    row = evaluate_question(make_orc(), QUESTION, "ragas", judge)
    assert "ragas_faithfulness_error" in row and "ragas_faithfulness" not in row
    assert row["ragas_answer_relevancy"] == 0.7 and row["completed"] is True


def test_judge_tokens_are_not_counted_as_agent_cost():
    base = evaluate_question(make_orc(), QUESTION, "none")["metrics"]["total_tokens"]
    replies = [json.dumps(OVERVIEW_JSON), json.dumps({"verdicts": []})]
    judged = evaluate_question(make_orc(replies), QUESTION, "own")["metrics"]["total_tokens"]
    assert judged == base


def test_compare_question_text():
    from eval.agent_eval import _question_text

    assert _question_text({"mode": "compare", "item_a": "A", "item_b": "B"}) == "Compare A and B"


def test_real_ragas_metrics_can_be_constructed_offline():
    pytest.importorskip("ragas")
    pytest.importorskip("instructor")
    judge = RagasJudge.from_settings(api_key="dummy-key")
    assert hasattr(judge._faithfulness, "ascore") and hasattr(judge._relevancy, "ascore")
    judge.close()
