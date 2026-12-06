#!/usr/bin/env python3
"""Limits of the ev-intelligence MCP server (plan F5-04): rate limit, circuit breaker and response size.

Pure Python with no dependency on the MCP SDK. All three are small on purpose: the server is read-only and stateless, so
the limits protect the host and the database, not the data.
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable

MAX_RESPONSE_BYTES = 200_000


class RateLimiter:
    """Token bucket per key: `per_minute` tokens a minute, `burst` at most at once. `per_minute` 0 turns it off."""

    def __init__(self, per_minute: int = 120, burst: int | None = None, clock: Callable[[], float] = time.monotonic):
        self.rate = max(0, per_minute) / 60.0
        self.burst = float(burst if burst is not None else max(1, per_minute // 4 or 1))
        self.clock = clock
        self.buckets: dict[str, tuple[float, float]] = {}

    def allow(self, key: str) -> tuple[bool, float]:
        """(allowed, seconds to wait when not allowed)."""
        if self.rate == 0:
            return True, 0.0
        now = self.clock()
        tokens, last = self.buckets.get(key, (self.burst, now))
        tokens = min(self.burst, tokens + (now - last) * self.rate)
        if tokens >= 1:
            self.buckets[key] = (tokens - 1, now)
            if len(self.buckets) > 10_000:                      # forget idle keys
                self.buckets = {k: v for k, v in self.buckets.items() if now - v[1] < 300}
            return True, 0.0
        self.buckets[key] = (tokens, now)
        return False, (1 - tokens) / self.rate


class CircuitOpen(Exception):
    pass


class CircuitBreaker:
    """Opens after `threshold` failures in a row and refuses calls for `cooldown` seconds; then lets one through."""

    def __init__(self, threshold: int = 3, cooldown: float = 30.0, clock: Callable[[], float] = time.monotonic):
        self.threshold, self.cooldown, self.clock = threshold, cooldown, clock
        self.failures = 0
        self.opened_at: float | None = None

    def check(self) -> None:
        if self.opened_at is not None and self.clock() - self.opened_at < self.cooldown:
            raise CircuitOpen(f"the database failed {self.failures} times in a row; retrying in "
                              f"{int(self.cooldown - (self.clock() - self.opened_at)) + 1} s")

    def success(self) -> None:
        self.failures, self.opened_at = 0, None

    def failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_at = self.clock()


def cap_response(result: Any, limit: int = MAX_RESPONSE_BYTES) -> Any:
    """An error result instead of one that is too large for a client to use."""
    if not isinstance(result, dict):
        return result
    size = len(json.dumps(result, ensure_ascii=False, default=str).encode("utf-8"))
    if size <= limit:
        return result
    return {"error": f"the result is {size} bytes, over the limit of {limit}; narrow the request (a name, a topic, a limit)",
            "code": "RESPONSE_TOO_LARGE"}
