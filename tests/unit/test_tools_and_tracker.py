import pytest

from src.observability import record_llm, span, start_run
from src.tools import default_registry
from src.tools.calculator import safe_eval
from src.tools.fetch_page import assert_public_url


class TestCalculator:
    def test_evaluates_arithmetic(self):
        assert safe_eval("(120-95)/95*100") == pytest.approx(26.3157, rel=1e-3)

    @pytest.mark.parametrize("expr", ["__import__('os')", "2**9999", "a+1", "open('f')"])
    def test_rejects_unsafe_input(self, expr):
        with pytest.raises(Exception):
            safe_eval(expr)


class TestRegistry:
    def test_declarations_expose_only_allowlisted_tools(self):
        names = [d["name"] for d in default_registry().declarations()]
        assert names == ["web_search", "fetch_page", "calculator"]

    def test_unknown_tool_returns_error_not_exception(self):
        out = default_registry().execute("rm_rf", {})
        assert out.content["error"].startswith("Unknown tool")

    def test_invalid_args_return_error(self):
        out = default_registry().execute("calculator", {"expression": 5 * "x" * 100})
        assert "error" in out.content

    def test_calculator_via_registry_is_tracked(self):
        tracker = start_run()
        out = default_registry().execute("calculator", {"expression": "2+2"})
        assert out.content["result"] == 4
        assert tracker.summary()["tool_calls"] == {"calculator": 1}


class TestFetchPageSSRF:
    @pytest.mark.parametrize(
        "url",
        ["http://127.0.0.1/", "http://localhost:8000", "file:///etc/passwd", "http://169.254.169.254/"],
    )
    def test_blocks_internal_and_non_http_urls(self, url):
        with pytest.raises(ValueError):
            assert_public_url(url)


def test_tracker_aggregates_tokens_cost_and_steps():
    tracker = start_run("r1")
    record_llm("gemini-2.5-flash", 1000, 500, 0.5)
    record_llm("gemini-2.5-flash", 1000, 500, 0.25)
    with span("analysis"):
        pass
    s = tracker.summary()
    assert s["llm_calls"] == 2 and s["total_tokens"] == 3000
    assert s["estimated_cost_usd"] == pytest.approx(2 * (1000 * 0.30 + 500 * 2.50) / 1e6)
    assert "analysis" in s["step_latency_ms"] and s["step_latency_ms"]["llm"] == 750


def test_unknown_model_cost_is_unknown_not_zero():
    tracker = start_run()
    record_llm("some-new-model", 10, 10, 0.1)
    s = tracker.summary()
    assert s["estimated_cost_usd"] is None and s["unpriced_models"] == ["some-new-model"]
    assert s["total_tokens"] == 20  # tokens are still counted


def test_price_can_be_configured_for_the_active_model(monkeypatch):
    from src.core.config import get_settings

    monkeypatch.setenv("GEMINI_MODEL", "my-model")
    monkeypatch.setenv("MODEL_PRICE_INPUT_PER_1M", "1.0")
    monkeypatch.setenv("MODEL_PRICE_OUTPUT_PER_1M", "2.0")
    get_settings.cache_clear()
    try:
        tracker = start_run()
        record_llm("my-model", 1_000_000, 500_000, 0.1)
        assert tracker.summary()["estimated_cost_usd"] == pytest.approx(2.0)
    finally:
        get_settings.cache_clear()
