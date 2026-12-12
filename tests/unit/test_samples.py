import json

import pytest
from fastapi.testclient import TestClient

import src.api.app as app_module
import src.api.samples as samples_module


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "a.md").write_text("# A\n\nhello <script>alert(1)</script>", encoding="utf-8")
    (tmp_path / "secret.md").write_text("# SECRET", encoding="utf-8")
    (tmp_path / "s" / "index.json").write_text(
        json.dumps([{"id": "a", "title": "Sample A", "mode": "overview", "topic": "A",
                     "depth": "short", "file": "a.md"}]),
        encoding="utf-8",
    )
    monkeypatch.setattr(samples_module, "SAMPLES_DIR", tmp_path / "s")
    return TestClient(app_module.app)


def test_list_hides_file_names(client):
    data = client.get("/samples").json()
    assert data == [{"id": "a", "title": "Sample A", "mode": "overview", "topic": "A", "depth": "short"}]


def test_sample_is_sanitized_html_and_marked_as_sample(client):
    body = client.get("/samples/a").json()
    assert body["sample"] is True and body["status"] == "success"
    assert "hello" in body["report_html"] and "<script>alert" not in body["report_html"]


@pytest.mark.parametrize("bad", ["b", "..%2Fsecret", "../secret", "a.md", "index"])
def test_only_listed_ids_are_served(client, bad):
    assert client.get(f"/samples/{bad}").status_code == 404


def test_samples_do_not_use_the_research_limits(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1")
    app_module.get_settings.cache_clear()
    assert all(client.get("/samples/a").status_code == 200 for _ in range(5))


def test_committed_samples_are_valid():
    """Every entry of the real samples/index.json points at an existing report."""
    entries = json.loads((samples_module.SAMPLES_DIR / "index.json").read_text(encoding="utf-8"))
    assert entries
    for entry in entries:
        assert (samples_module.SAMPLES_DIR / entry["file"]).read_text(encoding="utf-8").startswith("# ")
