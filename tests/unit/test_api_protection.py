"""Cost / abuse protection of the research endpoints."""

import threading

import pytest
from fastapi.testclient import TestClient

import src.api.app as app_module
from src.api.limits import SlidingWindowLimiter, TTLCache
from src.core.config import get_settings
from src.core.orchestrator import Orchestrator
from tests.fakes import FakeLLM, make_registry


@pytest.fixture
def client(monkeypatch):
    app_module.guard.reset()
    llm = FakeLLM()
    monkeypatch.setattr(app_module, "_orchestrator", Orchestrator(llm_client=llm, tools=make_registry()))
    c = TestClient(app_module.app)
    c.llm = llm
    yield c
    app_module.guard.reset()
    get_settings.cache_clear()


def configure(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k.upper(), str(v))
    get_settings.cache_clear()


def post(client, topic="Python", **headers):
    return client.post("/research/overview", json={"topic": topic}, headers=headers)


def test_rate_limit_per_minute_returns_429_with_retry_after(client, monkeypatch):
    configure(monkeypatch, rate_limit_per_minute=2)
    assert post(client, "a one").status_code == 200
    assert post(client, "b two").status_code == 200
    r = post(client, "c three")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1


def test_identical_requests_are_served_from_cache_without_llm_calls(client, monkeypatch):
    configure(monkeypatch, rate_limit_per_minute=1)
    first = post(client)
    assert first.status_code == 200 and "cached" not in first.json()
    calls = client.llm.generate_calls
    second = post(client, topic="  python  ")  # normalized: same request
    assert second.status_code == 200 and second.json()["cached"] is True
    assert client.llm.generate_calls == calls  # no new LLM call, and no rate-limit hit


def test_daily_run_cap(client, monkeypatch):
    configure(monkeypatch, daily_run_cap=1)
    assert post(client, "first topic").status_code == 200
    r = post(client, "second topic")
    assert r.status_code == 429 and "Daily capacity" in r.json()["detail"]


def test_daily_token_cap_uses_recorded_tokens(client, monkeypatch):
    configure(monkeypatch, daily_token_cap=100)
    assert post(client, "first topic").status_code == 200  # consumes > 100 tokens
    assert post(client, "second topic").status_code == 429


def test_concurrency_limit_rejects_instead_of_queueing(client, monkeypatch):
    configure(monkeypatch, max_concurrent_runs=1)
    release, entered = threading.Event(), threading.Event()
    real_run = app_module.get_orchestrator().run

    def slow_run(**kw):
        entered.set()
        release.wait(5)
        return real_run(**kw)

    monkeypatch.setattr(app_module.get_orchestrator(), "run", slow_run)
    result = {}
    t = threading.Thread(target=lambda: result.update(r=post(client, "slow topic")))
    t.start()
    assert entered.wait(5)
    busy = post(client, "other topic")
    release.set()
    t.join()
    assert busy.status_code == 429 and "busy" in busy.json()["detail"]
    assert result["r"].status_code == 200


def test_api_key_required_when_configured(client, monkeypatch):
    configure(monkeypatch, api_key="s3cret")
    assert post(client).status_code == 401
    assert post(client, **{"X-API-Key": "wrong"}).status_code == 401
    assert post(client, **{"X-API-Key": "s3cret"}).status_code == 200
    assert client.get("/health").status_code == 200  # health stays open


def test_api_key_is_checked_before_the_cache(client, monkeypatch):
    assert post(client).status_code == 200  # cached while no key was required
    configure(monkeypatch, api_key="s3cret")
    assert post(client).status_code == 401


def test_internal_errors_do_not_leak_details(client, monkeypatch):
    def boom(**kw):
        raise RuntimeError("secret provider detail sk-123")

    monkeypatch.setattr(app_module.get_orchestrator(), "run", boom)
    r = post(client, "crash topic")
    assert r.status_code == 500 and "sk-123" not in r.text and "secret" not in r.text


def test_x_forwarded_for_is_only_trusted_when_enabled(client, monkeypatch):
    configure(monkeypatch, rate_limit_per_minute=1)
    assert post(client, "one topic", **{"X-Forwarded-For": "1.1.1.1"}).status_code == 200
    # spoofed different IP must NOT reset the limit while proxy headers are untrusted
    assert post(client, "two topic", **{"X-Forwarded-For": "2.2.2.2"}).status_code == 429

    app_module.guard.reset()
    configure(monkeypatch, rate_limit_per_minute=1, trust_proxy_headers="true")
    assert post(client, "one topic", **{"X-Forwarded-For": "1.1.1.1"}).status_code == 200
    assert post(client, "two topic", **{"X-Forwarded-For": "2.2.2.2"}).status_code == 200  # different client


def test_security_headers_present(client):
    r = client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "SAMEORIGIN"


def test_limiter_and_cache_units():
    lim = SlidingWindowLimiter()
    assert lim.check_and_record("k", 2, 60) is None and lim.check_and_record("k", 2, 60) is None
    assert lim.check_and_record("k", 2, 60) >= 1
    assert lim.check_and_record("other", 2, 60) is None

    cache = TTLCache()
    cache.set("a", 1, ttl_s=60, max_size=2)
    cache.set("b", 2, ttl_s=60, max_size=2)
    cache.set("c", 3, ttl_s=60, max_size=2)  # evicts oldest
    assert cache.get("a") is None and cache.get("c") == 3
    cache.set("z", 1, ttl_s=0, max_size=2)
    assert cache.get("z") is None


def test_custom_endpoint_keeps_item_casing(client):
    seen = []
    from src.tools import ToolRegistry

    reg = make_registry(seen)
    assert isinstance(reg, ToolRegistry)
    app_module.get_orchestrator().tools = reg
    app_module.get_orchestrator().graph = __import__("src.graph", fromlist=["build_graph"]).build_graph(
        client.llm, reg, app_module.get_orchestrator().planner,
        app_module.get_orchestrator().analysis_agent, app_module.get_orchestrator().report_agent,
    )
    r = client.post("/research/custom", json={"query": "PostgreSQL VS MongoDB"})
    assert r.status_code == 200 and r.json()["mode"] == "compare"
    assert r.json()["item_a"] == "PostgreSQL" and r.json()["item_b"] == "MongoDB"
