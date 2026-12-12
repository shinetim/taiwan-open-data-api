"""Batch W: SDK example clients (Python + JS) contract tests.

Offline: fake transport, no network, no key, no quota. Guards the
quota-safe promises: local validation before any request, HTTP errors
never retried, network errors retried exactly once, in-memory cache,
and endpoint parity with api-manifest.json in BOTH languages.
"""
import io
import json
import os
import sys
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "examples", "sdk"))
from taiwan_open_data import TaiwanOpenData, TaiwanOpenDataError  # noqa: E402


class FakeResp:
    def __init__(self, payload):
        self._b = json.dumps(payload).encode()
    def read(self):
        return self._b
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False


def http_error(status, payload):
    return urllib.error.HTTPError(
        "https://x", status, "err", {},
        io.BytesIO(json.dumps(payload).encode()))


class SdkTest(unittest.TestCase):
    def client(self, opener, **kw):
        return TaiwanOpenData(api_key="test-key", opener=opener, **kw)

    def test_missing_key_fails_before_any_request(self):
        old = os.environ.pop("RAPIDAPI_KEY", None)
        try:
            with self.assertRaises(ValueError):
                TaiwanOpenData()
        finally:
            if old is not None:
                os.environ["RAPIDAPI_KEY"] = old

    def test_local_validation_uses_no_quota(self):
        calls = []
        api = self.client(lambda req, timeout: calls.append(req))
        for bad in (lambda: api.holiday_check(""),
                    lambda: api.workdays_count("2026-01-01", None),
                    lambda: api.fx_convert("abc"),
                    lambda: api.fx_convert(None)):
            with self.assertRaises(ValueError):
                bad()
        self.assertEqual(calls, [])

    def test_http_error_never_retried_and_shape_preserved(self):
        calls = []
        def opener(req, timeout):
            calls.append(req.full_url)
            raise http_error(400, {"error": "bad date",
                                   "code": "invalid_request",
                                   "retryable": False})
        api = self.client(opener)
        with self.assertRaises(TaiwanOpenDataError) as cm:
            api.holiday_check("nope")
        self.assertEqual(len(calls), 1)
        self.assertEqual((cm.exception.status, cm.exception.code,
                          cm.exception.retryable),
                         (400, "invalid_request", False))

    def test_gateway_error_without_shape_falls_back(self):
        def opener(req, timeout):
            raise urllib.error.HTTPError("https://x", 429, "err", {},
                                         io.BytesIO(b"slow down"))
        api = self.client(opener)
        with self.assertRaises(TaiwanOpenDataError) as cm:
            api.coverage()
        self.assertEqual((cm.exception.status, cm.exception.code,
                          cm.exception.retryable), (429, "http_error", False))

    def test_429_carries_retry_after_and_rate_headers(self):
        # Batch AF: the SDK must not discard the gateway's wait hint.
        import email.utils
        calls = []
        def opener(req, timeout):
            calls.append(1)
            raise urllib.error.HTTPError(
                "https://x", 429, "err",
                {"Retry-After": "120",
                 "x-ratelimit-requests-limit": "5000",
                 "x-ratelimit-requests-remaining": "0",
                 "x-ratelimit-requests-reset": "86400",
                 "x-ratelimit-remaining": "0"},
                io.BytesIO(b"slow down"))
        api = self.client(opener)
        with self.assertRaises(TaiwanOpenDataError) as cm:
            api.coverage()
        self.assertEqual(len(calls), 1)  # still never auto-retried
        self.assertEqual(cm.exception.retry_after, 120.0)
        self.assertEqual(cm.exception.rate_limit["requests_remaining"], "0")
        self.assertEqual(api.last_rate_limit["requests_limit"], "5000")
        # HTTP-date form, garbage form, and success-path recording.
        future = email.utils.formatdate(
            __import__("time").time() + 90, usegmt=True)
        for raw, lo, hi in ((future, 80, 95), ("garbage", None, None),
                            ("-5", None, None), ("inf", None, None),
                            ("9" * 400, None, None)):
            def opener2(req, timeout, raw=raw):
                raise urllib.error.HTTPError(
                    "https://x", 429, "err", {"Retry-After": raw},
                    io.BytesIO(b"x"))
            with self.assertRaises(TaiwanOpenDataError) as cm2:
                self.client(opener2).coverage()
            if lo is None:
                self.assertIsNone(cm2.exception.retry_after, raw)
            else:
                self.assertTrue(lo <= cm2.exception.retry_after <= hi)
        class Resp(FakeResp):
            headers = {"x-ratelimit-requests-remaining": "4999"}
        api2 = self.client(lambda req, timeout: Resp({"ok": 1}))
        api2.coverage()
        self.assertEqual(
            api2.last_rate_limit["requests_remaining"], "4999")

    def test_network_error_retried_exactly_once(self):
        calls = []
        def opener(req, timeout):
            calls.append(1)
            raise urllib.error.URLError("cold")
        api = self.client(opener)
        with self.assertRaises(TaiwanOpenDataError) as cm:
            api.coverage()
        self.assertEqual(len(calls), 2)
        self.assertEqual(cm.exception.code, "network_error")
        self.assertTrue(cm.exception.retryable)

    def test_network_retry_can_succeed(self):
        calls = []
        def opener(req, timeout):
            calls.append(1)
            if len(calls) == 1:
                raise TimeoutError("cold start")
            return FakeResp({"ok": True})
        self.assertEqual(self.client(opener).coverage(), {"ok": True})
        self.assertEqual(len(calls), 2)

    def test_cache_hit_and_expiry_and_key_header(self):
        calls, seen = [], {}
        now = [1000.0]
        def opener(req, timeout):
            calls.append(req.full_url)
            seen["key"] = req.get_header("X-rapidapi-key")
            return FakeResp({"n": len(calls)})
        api = self.client(opener, clock=lambda: now[0])
        self.assertEqual(api.weather_forecast("Taipei City"), {"n": 1})
        self.assertEqual(api.weather_forecast("Taipei City"), {"n": 1})
        self.assertEqual(len(calls), 1)          # second call free
        self.assertIn("city=Taipei+City", calls[0])
        self.assertEqual(seen["key"], "test-key")
        now[0] += 1801                            # weather TTL passed
        self.assertEqual(api.weather_forecast("Taipei City"), {"n": 2})
        api.clear_cache()
        self.assertEqual(api.weather_forecast("Taipei City"), {"n": 3})

    def test_malformed_success_body_not_cached(self):
        calls = []
        class BadResp(FakeResp):
            def __init__(self): self._b = b"<html>oops"
        def opener(req, timeout):
            calls.append(1)
            return BadResp() if len(calls) == 1 else FakeResp({"ok": 1})
        api = self.client(opener)
        with self.assertRaises(TaiwanOpenDataError) as cm:
            api.coverage()
        self.assertEqual(cm.exception.code, "invalid_response")
        self.assertEqual(api.coverage(), {"ok": 1})  # not poisoned cache
        self.assertEqual(len(calls), 2)

    def test_json_null_error_body_keeps_status(self):
        def opener(req, timeout):
            raise urllib.error.HTTPError("https://x", 503, "err", {},
                                         io.BytesIO(b"null"))
        with self.assertRaises(TaiwanOpenDataError) as cm:
            self.client(opener).coverage()
        self.assertEqual(cm.exception.status, 503)

    def test_caller_mutation_does_not_poison_cache(self):
        def opener(req, timeout):
            return FakeResp({"holidays": {"authoritative_years": [2026]}})
        api = self.client(opener)
        api.coverage()["holidays"]["authoritative_years"].append(1999)
        self.assertEqual(api.coverage()["holidays"]["authoritative_years"],
                         [2026])

    def test_all_manifest_endpoints_in_both_clients(self):
        manifest = json.load(open(os.path.join(ROOT, "api-manifest.json")))
        paths = [e["path"] for e in manifest["endpoints"]]
        self.assertEqual(len(paths), 10)
        py = open(os.path.join(ROOT, "examples/sdk/taiwan_open_data.py")).read()
        js = open(os.path.join(ROOT, "examples/sdk/taiwan-open-data.mjs")).read()
        for p in paths:
            self.assertIn(p, py, p)
            self.assertIn(p, js, p)
        for src in (py, js):  # no hard-coded key material, env only
            self.assertIn("RAPIDAPI_KEY", src)
            self.assertNotIn("YOUR_KEY", src)


if __name__ == "__main__":
    unittest.main()
