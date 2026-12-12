"""Batch AQ: observability guide claims locked to code + helper."""
import datetime, json, pathlib, sys, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "examples"))
import structured_log as sl

GUIDE = (ROOT / "docs/observability-and-debugging.md").read_text()
QUICK = (ROOT / "docs/quickstart.md").read_text()
STATUS = (ROOT / "docs/status-and-support.md").read_text()
EXREADME = (ROOT / "examples/README.md").read_text()
LISTING = (ROOT / "listing-copy.md").read_text()
SRC = (ROOT / "app/main.py").read_text()

class ObservabilityGuide(unittest.TestCase):
    def test_no_server_request_id_claim_matches_code(self):
        self.assertNotIn("X-Request-ID", SRC)
        self.assertNotIn("request_id", SRC)
        self.assertIn("No server request id", GUIDE)
        self.assertIn("cannot look a call up", GUIDE)
        self.assertIn("no SLA", GUIDE)

    def test_linked_everywhere(self):
        for text in (QUICK, STATUS, EXREADME, LISTING):
            self.assertIn("observability", text)
        self.assertIn("structured_log.py", EXREADME)

    def test_record_allowlist_and_levels(self):
        r = sl.build_log_record(
            endpoint="/v1/weather/forecast", status=200,
            data_status="stale", cache_status="stale",
            fetched_at="2026-12-11T10:00:00+08:00", latency_ms=812,
            rate_limit={"requests_remaining": "4999"},
            correlation_id=sl.new_correlation_id(), attempt=1,
            now=datetime.datetime(2026, 12, 11, tzinfo=datetime.timezone.utc))
        self.assertEqual(r["level"], "warn")          # stale, not info
        self.assertEqual(r["requests_remaining"], 4999)
        self.assertEqual(json.loads(sl.dumps(r)), r)  # one JSON line
        self.assertEqual(sl.build_log_record(
            endpoint="/v1/coverage", status=200)["level"], "info")
        self.assertEqual(sl.build_log_record(
            endpoint="/v1/coverage", status=429)["level"], "warn")
        self.assertEqual(sl.build_log_record(
            endpoint="/v1/coverage", status=502)["level"], "error")
        self.assertEqual(sl.build_log_record(
            endpoint="/v1/coverage", status=None)["level"], "error")

    def test_garbage_never_echoed(self):
        r = sl.build_log_record(
            endpoint="/v1/weather/forecast?rapidapi-key=SECRET",
            status="200", code="x; DROP", data_status="live SECRET",
            fetched_at="yesterday SECRET", latency_ms=float("inf"),
            rate_limit={"requests_remaining": "lots"},
            correlation_id="has space SECRET", attempt=True)
        blob = sl.dumps(r)
        self.assertNotIn("SECRET", blob)
        self.assertEqual(r["endpoint"], "other")
        for field in ("status", "code", "data_status", "fetched_at",
                      "latency_ms", "requests_remaining",
                      "correlation_id", "attempt"):
            self.assertIsNone(r[field], field)
        # unknown quota is None, never 0; bool is not a number
        self.assertIsNone(sl.build_log_record(
            endpoint="/health", rate_limit={"requests_remaining": True}
        )["requests_remaining"])
        self.assertIsNone(sl.build_log_record(
            endpoint="/health", latency_ms=True)["latency_ms"])

    def test_sol_regressions(self):
        # unknown enum-shaped values and free-form ids are dropped
        r = sl.build_log_record(endpoint="/v1/coverage", status=200,
            code="customer_private_note", data_status="customer_private_note",
            cache_status="customer_private_note",
            correlation_id="user@example.com", served_from="carrier_pigeon")
        self.assertIsNone(r["code"]); self.assertIsNone(r["data_status"])
        self.assertIsNone(r["cache_status"]); self.assertIsNone(r["correlation_id"])
        self.assertEqual(r["served_from"], "unknown")
        # overflow never crashes logging
        self.assertIsNone(sl.build_log_record(
            endpoint="/health", latency_ms=10**400)["latency_ms"])
        self.assertIsNone(sl.build_log_record(
            endpoint="/health", rate_limit={"requests_remaining": 10**400}
        )["requests_remaining"])
        # guide honesty fixes
        self.assertIn("raw URLs belong", GUIDE)
        self.assertIn("logical call", GUIDE)
        self.assertIn("Freshness bound passed", GUIDE)
        self.assertNotIn("60–90", GUIDE)
        self.assertNotIn("gets an answer", GUIDE)

if __name__ == "__main__":
    unittest.main()
