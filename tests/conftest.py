import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Never hit real APIs in tests
os.environ.setdefault("GEMINI_API_KEY", "test-key")
os.environ.setdefault("TAVILY_API_KEY", "test-key")


@pytest.fixture(autouse=True)
def _reset_guardrail_stats():
    from src.guardrails import stats

    stats.reset()
    yield


@pytest.fixture(autouse=True)
def _reset_api_guard():
    """Rate-limit / cache state is process-global; isolate every test."""
    import src.api.app as app_module
    from src.core.config import get_settings

    app_module.guard.reset()
    yield
    app_module.guard.reset()
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _isolated_reports(tmp_path, monkeypatch):
    """ReportAgent writes into ./reports; keep test output out of the repo."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "reports").mkdir()
    (tmp_path / "static").mkdir()
    yield
