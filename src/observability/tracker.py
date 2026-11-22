"""
Per-run token, cost and latency tracking.

A ``RunTracker`` is bound to the current execution context with
``start_run()``. LLM and tool wrappers call ``record_llm`` / ``record_tool`` /
``span`` without needing the tracker passed around; if no run is active the
calls are no-ops. ``summary()`` is attached to every API response as ``metrics``.
"""

import contextvars
import logging
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Iterator, Optional

logger = logging.getLogger("observability")

# Estimated USD per 1M tokens (input, output). Update when provider pricing changes.
PRICING_USD_PER_1M: dict[str, tuple[float, float]] = {
    # Paid tier, standard. Source: Google AI Studio pricing page, read 2026-11-23.
    # NOTE: gemini-3.6-flash doubles to $1.50 / $7.50 on 2027-01-01.
    "gemini-3.6-flash": (0.75, 3.75),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-pro": (1.25, 10.00),
}


def _price(model: str) -> Optional[tuple[float, float]]:
    from src.core.config import get_settings

    s = get_settings()
    if (
        model == s.gemini_model
        and s.model_price_input_per_1m is not None
        and s.model_price_output_per_1m is not None
    ):
        return s.model_price_input_per_1m, s.model_price_output_per_1m
    return PRICING_USD_PER_1M.get(model)


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> Optional[float]:
    """Estimated USD cost, or None when the model has no known price."""
    price = _price(model)
    if price is None:
        return None
    return (input_tokens * price[0] + output_tokens * price[1]) / 1_000_000


class RunTracker:
    def __init__(self, run_id: Optional[str] = None) -> None:
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self._lock = threading.Lock()
        self._started = time.perf_counter()
        self.llm_calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost_usd = 0.0
        self.unpriced_models: set[str] = set()
        self.tool_calls: dict[str, int] = {}
        self.step_ms: dict[str, float] = {}

    def record_llm(self, model: str, input_tokens: int, output_tokens: int, latency_s: float) -> None:
        with self._lock:
            self.llm_calls += 1
            self.input_tokens += input_tokens
            self.output_tokens += output_tokens
            cost = estimate_cost(model, input_tokens, output_tokens)
            if cost is None:
                self.unpriced_models.add(model)
            else:
                self.cost_usd += cost
            self.step_ms["llm"] = self.step_ms.get("llm", 0.0) + latency_s * 1000
        logger.info(
            "llm_call run_id=%s model=%s in=%d out=%d latency_ms=%.0f",
            self.run_id, model, input_tokens, output_tokens, latency_s * 1000,
        )

    def record_step(self, name: str, latency_s: float) -> None:
        with self._lock:
            self.step_ms[name] = self.step_ms.get(name, 0.0) + latency_s * 1000

    def record_tool(self, name: str, latency_s: float) -> None:
        with self._lock:
            self.tool_calls[name] = self.tool_calls.get(name, 0) + 1
            self.step_ms[f"tool:{name}"] = self.step_ms.get(f"tool:{name}", 0.0) + latency_s * 1000

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def summary(self) -> dict:
        with self._lock:
            return {
                "run_id": self.run_id,
                "llm_calls": self.llm_calls,
                "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "total_tokens": self.input_tokens + self.output_tokens,
                # None = at least one model has no known price (set MODEL_PRICE_*_PER_1M)
                "estimated_cost_usd": None if self.unpriced_models else round(self.cost_usd, 6),
                "unpriced_models": sorted(self.unpriced_models),
                "tool_calls": dict(self.tool_calls),
                "latency_ms": round((time.perf_counter() - self._started) * 1000),
                "step_latency_ms": {k: round(v) for k, v in self.step_ms.items()},
            }


_current: contextvars.ContextVar[Optional[RunTracker]] = contextvars.ContextVar(
    "run_tracker", default=None
)


def start_run(run_id: Optional[str] = None) -> RunTracker:
    tracker = RunTracker(run_id)
    _current.set(tracker)
    return tracker


def current_tracker() -> Optional[RunTracker]:
    return _current.get()


def record_llm(model: str, input_tokens: int, output_tokens: int, latency_s: float) -> None:
    tracker = _current.get()
    if tracker:
        tracker.record_llm(model, input_tokens, output_tokens, latency_s)


def record_tool(name: str, latency_s: float) -> None:
    tracker = _current.get()
    if tracker:
        tracker.record_tool(name, latency_s)


@contextmanager
def span(name: str) -> Iterator[None]:
    """Time a pipeline step: ``with span("analysis"): ...``."""
    start = time.perf_counter()
    try:
        yield
    finally:
        tracker = _current.get()
        if tracker:
            tracker.record_step(name, time.perf_counter() - start)
