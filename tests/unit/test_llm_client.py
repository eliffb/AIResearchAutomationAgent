"""GeminiClient with a fake SDK client (no network): usage tracking, tool turns, message conversion."""

from types import SimpleNamespace

import pytest
from google.genai import types

from src.core.llm_client import GeminiClient, ToolCall
from src.observability import start_run


def sdk_response(parts, usage=(10, 5, 2), text=None):
    content = types.Content(role="model", parts=parts)
    meta = SimpleNamespace(prompt_token_count=usage[0], candidates_token_count=usage[1], thoughts_token_count=usage[2])
    return SimpleNamespace(usage_metadata=meta, candidates=[SimpleNamespace(content=content)], text=text)


@pytest.fixture
def client():
    c = GeminiClient(model_name="test-model")
    c.seen = []

    def generate_content(model, contents, config):
        c.seen.append((model, contents, config))
        return c.reply

    c._client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    return c


def test_model_comes_from_settings_by_default(monkeypatch):
    from src.core.config import get_settings

    monkeypatch.setenv("GEMINI_MODEL", "some-model")
    get_settings.cache_clear()
    assert GeminiClient().model_name == "some-model"
    assert GeminiClient(model_name="explicit").model_name == "explicit"


def test_thinking_level_is_low_by_default_for_gemini_3(client):
    client.model_name = "gemini-3.6-flash"
    client.reply = sdk_response([], text="ok")
    client.generate("hi")
    client.generate_with_tools([{"role": "user", "text": "go"}], [])
    for _, _, config in client.seen:
        assert config.thinking_config.thinking_level == types.ThinkingLevel.LOW


@pytest.mark.parametrize("level,model", [("default", "gemini-3.6-flash"), ("low", "gemini-2.5-flash")])
def test_thinking_override_is_skipped_when_disabled_or_unsupported(client, level, model):
    client.thinking_level, client.model_name = level, model
    client.reply = sdk_response([], text="ok")
    client.generate("hi")
    assert client.seen[0][2].thinking_config is None


def test_thinking_level_can_be_configured(monkeypatch):
    from src.core.config import get_settings

    monkeypatch.setenv("GEMINI_THINKING_LEVEL", "minimal")
    get_settings.cache_clear()
    assert GeminiClient(model_name="gemini-3.6-flash")._thinking_config().thinking_level == types.ThinkingLevel.MINIMAL


def test_generate_tracks_tokens_including_thinking_and_sets_json_mode(client):
    client.reply = sdk_response([], usage=(100, 20, 30), text='{"ok": true}')
    tracker = start_run()
    assert client.generate("hi", json_mode=True) == '{"ok": true}'
    s = tracker.summary()
    assert s["input_tokens"] == 100 and s["output_tokens"] == 50 and s["llm_calls"] == 1
    assert client.seen[0][2].response_mime_type == "application/json"
    client.generate("plain")
    assert client.seen[1][2].response_mime_type is None


def test_empty_response_is_an_error(client):
    client.reply = sdk_response([], text="")
    with pytest.raises(ValueError, match="empty"):
        client.generate("hi")


def test_generate_with_tools_returns_calls_and_ignores_thought_text(client):
    client.reply = sdk_response([
        types.Part(text="internal reasoning", thought=True),
        types.Part.from_function_call(name="web_search", args={"query": "python"}),
        types.Part.from_function_call(name="calculator", args={"expression": "1+1"}),
    ])
    turn = client.generate_with_tools([{"role": "user", "text": "go"}], [
        {"name": "web_search", "description": "d", "parameters": {"type": "object", "properties": {}}},
    ])
    assert [(c.name, c.args) for c in turn.calls] == [("web_search", {"query": "python"}), ("calculator", {"expression": "1+1"})]
    assert turn.text == "" and turn.raw is not None
    config = client.seen[0][2]
    assert config.automatic_function_calling.disable is True  # we execute tools ourselves
    assert config.tools[0].function_declarations[0].name == "web_search"


def test_text_only_turn(client):
    client.reply = sdk_response([types.Part(text="DONE")])
    turn = client.generate_with_tools([{"role": "user", "text": "go"}], [])
    assert turn.text == "DONE" and turn.calls == []


def test_message_conversion_groups_parallel_tool_results_and_replays_raw(client):
    raw = types.Content(role="model", parts=[types.Part.from_function_call(name="a", args={})])
    msgs = [
        {"role": "user", "text": "task"},
        {"role": "model", "text": "", "calls": [ToolCall("a", {}), ToolCall("b", {})], "raw": raw},
        {"role": "tool", "name": "a", "content": {"r": 1}},
        {"role": "tool", "name": "b", "content": {"r": 2}},
        {"role": "model", "text": "thinking", "calls": [ToolCall("c", {"x": 1})]},
    ]
    contents = GeminiClient._to_contents(msgs)
    assert [(c.role, len(c.parts)) for c in contents] == [("user", 1), ("model", 1), ("user", 2), ("model", 2)]
    assert contents[1] is raw  # provider-native content is replayed verbatim
    assert contents[2].parts[0].function_response.name == "a"
