"""
Claude as an independent judge (evaluation only; the research pipeline stays on Gemini).

It has the same ``generate(prompt, json_mode)`` interface as ``GeminiClient`` so the
judge prompts of the eval harness run unchanged. Using a different model family than
the generator removes the bias of a model grading its own family's output.

Credentials come from the environment like any Anthropic SDK client:
``ANTHROPIC_API_KEY`` or a profile from ``ant auth login``. The SDK is imported lazily,
so the rest of the project (and CI) works without it: pip install -r requirements-dev.txt
"""

import os
from typing import Any, Optional

DEFAULT_JUDGE_MODEL = "claude-sonnet-5-5"
# USD per 1M tokens (input, output); used only to report what an eval run cost.
PRICES = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-5-5": (4.0, 20.0),
}


class JudgeRefused(RuntimeError):
    """The model declined to answer (stop_reason == "refusal")."""


class AnthropicJudge:
    def __init__(self, model_name: Optional[str] = None, max_tokens: int = 4096, client: Any = None) -> None:
        self.model_name = model_name or os.getenv("JUDGE_MODEL", DEFAULT_JUDGE_MODEL)
        self.max_tokens = max_tokens
        if client is None:
            try:
                import anthropic
            except ImportError as e:  # pragma: no cover - depends on optional install
                raise RuntimeError("The anthropic SDK is not installed. Run: pip install -r requirements-dev.txt") from e
            client = anthropic.Anthropic()
        self._client = client
        self.input_tokens = 0
        self.output_tokens = 0
        self.served_by: set[str] = set()

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def cost_usd(self) -> Optional[float]:
        price = PRICES.get(self.model_name)
        if price is None:
            return None
        return round((self.input_tokens * price[0] + self.output_tokens * price[1]) / 1_000_000, 5)

    def generate(self, prompt: str, json_mode: bool = False) -> str:
        """One judge call. ``json_mode`` is accepted for interface parity: the prompts
        already say "JSON only" and the caller parses defensively."""
        response = self._client.messages.create(
            model=self.model_name,
            max_tokens=self.max_tokens,
            # Judging needs reading, not long reasoning: low effort keeps it cheap and fast.
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": prompt}],
        )
        self.input_tokens += response.usage.input_tokens
        self.output_tokens += response.usage.output_tokens
        self.served_by.add(response.model)
        if response.stop_reason == "refusal":
            raise JudgeRefused(f"{self.model_name} declined to judge this item")
        return "".join(block.text for block in response.content if block.type == "text")
