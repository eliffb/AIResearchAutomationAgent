"""
LLM client for Google Gemini (``google-genai`` SDK).

``LLMClient`` is the small interface the rest of the code depends on, so a
second provider (e.g. OpenAI) can be added without touching agents.
``GeminiClient`` records token usage and latency into the active run tracker.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from google import genai
from google.genai import types

from src.core.config import get_settings
from src.observability import record_llm

logger = logging.getLogger(__name__)

@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]


@dataclass
class ToolTurn:
    """One model turn in a tool-calling conversation."""

    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    raw: Any = None  # provider-native content, replayed verbatim on the next turn


# Provider-neutral conversation messages:
#   {"role": "user",  "text": str}
#   {"role": "model", "text": str, "calls": [ToolCall], "raw": Any}
#   {"role": "tool",  "name": str, "content": dict}
Message = dict[str, Any]


class LLMClient(Protocol):
    """Minimal provider-agnostic interface used by the agents."""

    model_name: str

    def generate(self, prompt: str, json_mode: bool = False) -> str: ...

    def generate_with_tools(self, messages: list[Message], tools: list[dict]) -> ToolTurn: ...


class GeminiClient:
    """Gemini implementation of ``LLMClient``.

    The API key is read from GEMINI_API_KEY (legacy LLM_API_KEY also accepted).
    """

    def __init__(self, model_name: str | None = None, timeout_s: float = 60.0) -> None:
        settings = get_settings()
        api_key = settings.effective_llm_key
        # The SDK client is created lazily-safe: a missing key fails at call time
        # with a clear message rather than at import/startup.
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=int(timeout_s * 1000),
                # Transient overload / rate-limit errors are common on shared and
                # free tiers: retry a few times with exponential backoff.
                retry_options=types.HttpRetryOptions(
                    attempts=5, initial_delay=2.0, max_delay=30.0, exp_base=2.0,
                    http_status_codes=[429, 500, 502, 503, 504],
                ),
            ),
        )
        self.model_name = model_name or settings.gemini_model
        self.thinking_level = settings.gemini_thinking_level.strip().lower()

    def _thinking_config(self) -> types.ThinkingConfig | None:
        """Thinking level for Gemini 3 models; None keeps the model default."""
        level = self.thinking_level
        if level in ("", "default", "none") or not self.model_name.startswith("gemini-3"):
            return None
        return types.ThinkingConfig(thinking_level=level.upper())

    def generate(self, prompt: str, json_mode: bool = False) -> str:
        """Generate text for ``prompt``; with ``json_mode`` the model returns raw JSON."""
        config = types.GenerateContentConfig(
            response_mime_type="application/json" if json_mode else None,
            thinking_config=self._thinking_config(),
        )
        response = self._call(prompt, config)
        text = response.text
        if not text:
            raise ValueError("LLM returned an empty response")
        return text

    def generate_with_tools(self, messages: list[Message], tools: list[dict]) -> ToolTurn:
        """One tool-calling turn. The model may answer in text and/or request tools;
        executing the tools is the caller's job (automatic calling is disabled)."""
        declarations = [
            types.FunctionDeclaration(
                name=t["name"], description=t["description"],
                parameters_json_schema=t["parameters"],
            )
            for t in tools
        ]
        config = types.GenerateContentConfig(
            tools=[types.Tool(function_declarations=declarations)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            thinking_config=self._thinking_config(),
        )
        response = self._call(self._to_contents(messages), config)
        content = response.candidates[0].content if response.candidates else None
        parts = (content.parts or []) if content else []
        calls = [
            ToolCall(name=p.function_call.name, args=dict(p.function_call.args or {}))
            for p in parts
            if p.function_call
        ]
        text = "".join(p.text for p in parts if p.text and not p.thought)
        return ToolTurn(text=text, calls=calls, raw=content)

    # ------------------------------------------------------------ internals

    def _call(self, contents: Any, config: types.GenerateContentConfig):
        """Single SDK call + token/latency tracking."""
        start = time.perf_counter()
        response = self._client.models.generate_content(
            model=self.model_name, contents=contents, config=config
        )
        usage = response.usage_metadata
        record_llm(
            self.model_name,
            (usage.prompt_token_count or 0) if usage else 0,
            ((usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)) if usage else 0,
            time.perf_counter() - start,
        )
        return response

    @staticmethod
    def _to_contents(messages: list[Message]) -> list[types.Content]:
        contents: list[types.Content] = []
        for m in messages:
            role = m["role"]
            if role == "tool":
                part = types.Part.from_function_response(name=m["name"], response=m["content"])
                last = contents[-1] if contents else None
                if last is not None and last.role == "user" and last.parts and last.parts[-1].function_response:
                    last.parts.append(part)  # parallel tool results share one Content
                else:
                    contents.append(types.Content(role="user", parts=[part]))
                continue
            if role == "user":
                contents.append(types.Content(role="user", parts=[types.Part.from_text(text=m["text"])]))
            elif role == "model":
                if m.get("raw") is not None:  # replay original content (keeps thought signatures)
                    contents.append(m["raw"])
                    continue
                parts = [types.Part.from_text(text=m["text"])] if m.get("text") else []
                parts += [types.Part.from_function_call(name=c.name, args=c.args) for c in m.get("calls", [])]
                contents.append(types.Content(role="model", parts=parts))
        return contents
