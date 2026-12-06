"""Tests of the limits of the MCP server (tools/ev_limits.py, plan F5-04)."""
import asyncio
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import ev_limits as L  # noqa: E402

try:
    import ev_kb_mcp
    HAVE_MCP = True
except ImportError:  # pragma: no cover
    HAVE_MCP = False


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class TestRateLimiter(unittest.TestCase):
    def test_burst_then_refuse_then_refill(self):
        clock = Clock()
        rl = L.RateLimiter(60, burst=3, clock=clock)            # 1 token a second
        self.assertEqual([rl.allow("a")[0] for _ in range(4)], [True, True, True, False])
        ok, wait = rl.allow("a")
        self.assertFalse(ok)
        self.assertGreater(wait, 0)
        clock.t += 1.0
        self.assertTrue(rl.allow("a")[0])

    def test_keys_are_independent_and_zero_turns_it_off(self):
        rl = L.RateLimiter(60, burst=1, clock=Clock())
        self.assertTrue(rl.allow("a")[0])
        self.assertTrue(rl.allow("b")[0])
        off = L.RateLimiter(0)
        self.assertTrue(all(off.allow("a")[0] for _ in range(1000)))


class TestBreaker(unittest.TestCase):
    def test_opens_after_the_threshold_and_closes_after_the_cooldown(self):
        clock = Clock()
        b = L.CircuitBreaker(threshold=2, cooldown=10, clock=clock)
        b.failure()
        b.check()                                                # one failure: still closed
        b.failure()
        with self.assertRaises(L.CircuitOpen):
            b.check()
        clock.t += 11
        b.check()                                                # cooldown over: one call may pass
        b.success()
        b.failure()
        b.check()

    def test_success_resets_the_count(self):
        b = L.CircuitBreaker(threshold=2, clock=Clock())
        b.failure()
        b.success()
        b.failure()
        b.check()


class TestCap(unittest.TestCase):
    def test_small_result_is_unchanged_and_large_one_is_an_error(self):
        small = {"a": 1}
        self.assertEqual(L.cap_response(small, 1000), small)
        big = L.cap_response({"text": "x" * 5000}, 1000)
        self.assertEqual(big["code"], "RESPONSE_TOO_LARGE")
        self.assertNotIn("text", big)


@unittest.skipUnless(HAVE_MCP, "mcp 2.x package is missing")
class TestMiddleware(unittest.TestCase):
    def run_requests(self, limiter, n, path="/mcp"):
        statuses = []

        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        mw = ev_kb_mcp.RateLimit(app, limiter)

        async def one():
            out = []

            async def send(msg):
                if msg["type"] == "http.response.start":
                    out.append(msg["status"])
            await mw({"type": "http", "path": path, "client": ("1.2.3.4", 1)}, None, send)
            return out[0]

        async def go():
            for _ in range(n):
                statuses.append(await one())
        asyncio.run(go())
        return statuses

    def test_over_the_limit_gets_429_and_healthz_is_exempt(self):
        self.assertEqual(self.run_requests(L.RateLimiter(60, burst=2, clock=Clock()), 4), [200, 200, 429, 429])
        self.assertEqual(self.run_requests(L.RateLimiter(60, burst=1, clock=Clock()), 3, "/healthz"), [200, 200, 200])

    def test_a_large_result_becomes_an_error_in_the_envelope(self):
        import os
        old = os.environ.get("EV_KB_MAX_RESPONSE")
        os.environ["EV_KB_MAX_RESPONSE"] = "500"
        try:
            r = ev_kb_mcp.ev_message()                          # about 24 KB without a filter
        finally:
            os.environ.pop("EV_KB_MAX_RESPONSE") if old is None else os.environ.__setitem__("EV_KB_MAX_RESPONSE", old)
        self.assertEqual((r["status"], r["code"]), ("error", "RESPONSE_TOO_LARGE"))

    def test_the_breaker_short_circuits_database_tools(self):
        import os
        os.environ["EV_KB_BACKEND"] = "db"
        try:
            for _ in range(ev_kb_mcp.BREAKER.threshold):
                ev_kb_mcp.BREAKER.failure()
            r = ev_kb_mcp.ev_message(name="Reset")
            self.assertEqual(r["code"], "TEMPORARILY_UNAVAILABLE")
        finally:
            os.environ.pop("EV_KB_BACKEND", None)
            ev_kb_mcp.BREAKER.success()


if __name__ == "__main__":
    unittest.main()
