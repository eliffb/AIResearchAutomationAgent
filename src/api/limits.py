"""
Abuse and cost protection for the research endpoints.

The agent calls a billed LLM API, so a public endpoint without limits is a way
for anyone to run up the bill. Layers (all configurable, see Settings):
  1. optional API key (X-API-Key)
  2. result cache: identical requests cost nothing and bypass the limits below
  3. per-IP sliding-window rate limit (per minute and per day)
  4. global daily caps on runs and tokens
  5. bounded concurrency (non-blocking: busy -> 429, never queues unbounded)
"""

import hmac
import threading
import time
from collections import OrderedDict, deque
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator, Optional

from fastapi import HTTPException, Request

from src.core.config import get_settings

MAX_TRACKED_CLIENTS = 10_000


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def check_and_record(self, key: str, limit: int, window_s: float) -> Optional[int]:
        """Record a hit. Returns None if allowed, else seconds until a slot frees up."""
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > MAX_TRACKED_CLIENTS:  # bound memory under key-spraying
                self._hits.clear()
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] >= window_s:
                q.popleft()
            if len(q) >= limit:
                return max(1, int(window_s - (now - q[0])))
            q.append(now)
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class DailyBudget:
    """Global per-UTC-day caps on runs and tokens."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self._day = self._today()
        self.runs = 0
        self.tokens = 0

    @staticmethod
    def _today() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _roll(self) -> None:
        if self._day != self._today():
            self._day, self.runs, self.tokens = self._today(), 0, 0

    def try_start_run(self, run_cap: int, token_cap: int) -> bool:
        with self._lock:
            self._roll()
            if self.runs >= run_cap or self.tokens >= token_cap:
                return False
            self.runs += 1
            return True

    def record_tokens(self, tokens: int) -> None:
        with self._lock:
            self._roll()
            self.tokens += max(0, tokens)


class TTLCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            item = self._data.get(key)
            if item is None:
                return None
            expires, value = item
            if expires < time.monotonic():
                del self._data[key]
                return None
            self._data.move_to_end(key)
            return value

    def set(self, key: str, value: Any, ttl_s: float, max_size: int) -> None:
        if ttl_s <= 0 or max_size <= 0:
            return
        with self._lock:
            self._data[key] = (time.monotonic() + ttl_s, value)
            self._data.move_to_end(key)
            while len(self._data) > max_size:
                self._data.popitem(last=False)

    def reset(self) -> None:
        with self._lock:
            self._data.clear()


class RequestGuard:
    def __init__(self) -> None:
        self.limiter = SlidingWindowLimiter()
        self.budget = DailyBudget()
        self.cache = TTLCache()
        self._slots: Optional[threading.BoundedSemaphore] = None
        self._slots_size = 0
        self._slots_lock = threading.Lock()

    def reset(self) -> None:
        self.limiter.reset()
        self.budget.reset()
        self.cache.reset()
        self._slots = None

    # -- identity ---------------------------------------------------------

    @staticmethod
    def client_id(request: Request) -> str:
        if get_settings().trust_proxy_headers:
            forwarded = request.headers.get("x-forwarded-for", "")
            if forwarded:  # last hop = the address the platform's proxy actually saw
                return forwarded.split(",")[-1].strip()
        return request.client.host if request.client else "unknown"

    @staticmethod
    def check_api_key(request: Request) -> None:
        expected = get_settings().api_key
        if not expected:
            return
        supplied = request.headers.get("x-api-key", "")
        if not hmac.compare_digest(supplied.encode(), expected.encode()):
            raise HTTPException(status_code=401, detail="Missing or invalid API key")

    # -- admission --------------------------------------------------------

    def _semaphore(self) -> threading.BoundedSemaphore:
        size = get_settings().max_concurrent_runs
        with self._slots_lock:
            if self._slots is None or self._slots_size != size:
                self._slots, self._slots_size = threading.BoundedSemaphore(size), size
            return self._slots

    @contextmanager
    def admit(self, client: str) -> Iterator[None]:
        """Admission control for one uncached agent run (raises HTTP 429 when refused)."""
        s = get_settings()
        for limit, window in ((s.rate_limit_per_minute, 60), (s.rate_limit_per_day, 86_400)):
            retry = self.limiter.check_and_record(f"{client}:{window}", limit, window)
            if retry is not None:
                raise HTTPException(
                    status_code=429, detail="Rate limit exceeded. Try again later.",
                    headers={"Retry-After": str(retry)},
                )
        if not self.budget.try_start_run(s.daily_run_cap, s.daily_token_cap):
            raise HTTPException(
                status_code=429, detail="Daily capacity of this demo is exhausted. Try again tomorrow.",
                headers={"Retry-After": "3600"},
            )
        sem = self._semaphore()
        if not sem.acquire(blocking=False):
            raise HTTPException(
                status_code=429, detail="Server is busy. Try again in a moment.", headers={"Retry-After": "10"}
            )
        try:
            yield
        finally:
            sem.release()
