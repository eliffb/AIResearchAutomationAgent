"""Thread-safe guardrail trigger counters (feeds the eval's guardrail table)."""

import logging
import threading
from collections import Counter

logger = logging.getLogger("guardrails")


class GuardrailStats:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: Counter[str] = Counter()

    def record(self, name: str, n: int = 1, **context) -> None:
        """Count a trigger and emit a structured log line (never the raw content)."""
        with self._lock:
            self._counts[name] += n
        logger.warning("guardrail_triggered name=%s count=%d %s", name, n, context or "")

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()


stats = GuardrailStats()
