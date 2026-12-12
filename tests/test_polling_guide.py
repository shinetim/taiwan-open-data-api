"""Locks docs/webhooks-and-polling.md claims to code + example behaviour."""
import pathlib
import random
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from polling_change_detector import (  # noqa: E402
    ChangeDetector, fingerprint, monthly_requests, next_delay)

GUIDE = (ROOT / "docs" / "webhooks-and-polling.md").read_text()
QUICK = (ROOT / "docs" / "quickstart.md").read_text()
MAIN = (ROOT / "app" / "main.py").read_text()


class DetectorTests(unittest.TestCase):
    def test_volatile_fields_do_not_trigger_change(self):
        d = ChangeDetector()
        a = {"rate": 31.5, "date": "2026-12-10", "data_status": "live",
             "fetched_at": "t1", "cache_status": "miss"}
        b = dict(a, fetched_at="t2", cache_status="hit")
        self.assertTrue(d.changed(a))    # first sighting
        self.assertFalse(d.changed(b))   # refresh only, same data

    def test_real_and_stale_changes_trigger(self):
        d = ChangeDetector()
        base = {"rate": 31.5, "data_status": "live", "fetched_at": "t1"}
        self.assertTrue(d.changed(base))
        self.assertTrue(d.changed(dict(base, data_status="stale")))
        self.assertTrue(d.changed(dict(base, rate=31.6)))

    def test_nested_last_refresh_ignored_key_order_irrelevant(self):
        a = {"weather": {"last_refresh": "t1"}, "x": [1, {"y": 2}]}
        b = {"x": [1, {"y": 2}], "weather": {"last_refresh": "t9"}}
        self.assertEqual(fingerprint(a), fingerprint(b))

    def test_quota_math_matches_guide_table(self):
        self.assertEqual(monthly_requests(86400), 30)
        self.assertEqual(monthly_requests(1800), 1440)
        self.assertEqual(monthly_requests(3600), 720)
        self.assertEqual(monthly_requests(60), 43200)
        self.assertEqual(monthly_requests(1800, pollers=10), 14400)
        with self.assertRaises(ValueError):
            monthly_requests(0)

    def test_backoff_doubles_caps_and_jitters_up_only(self):
        rng = random.Random(7)
        for failures, lo, hi in [(0, 1800, 1980), (1, 3600, 3960),
                                 (5, 7200, 7920)]:
            delay = next_delay(1800, failures, rng=rng)
            self.assertTrue(lo <= delay <= hi, (failures, delay))


class GuideClaimTests(unittest.TestCase):
    def test_no_webhook_no_etag_claims_match_code(self):
        self.assertIn("no webhooks", GUIDE)
        self.assertIn("no ETag", GUIDE)
        # Server really has no conditional-request handling.
        self.assertNotIn("If-None-Match", MAIN)
        self.assertNotIn("ETag", MAIN)

    def test_cache_control_wording_matches_code(self):
        # Paid responses are private; docs must never say public.
        self.assertIn('"private, max-age=300"', MAIN)
        self.assertIn("private, max-age=300", GUIDE)
        self.assertNotIn("public, max-age=300", QUICK)
        self.assertIn("private, max-age=300", QUICK)

    def test_guide_numbers_and_links(self):
        for token in ("1,440", "43,200", "rate-limits-and-quota.md",
                      "polling_change_detector.py", "official_csv_revision"):
            self.assertIn(token, GUIDE)


if __name__ == "__main__":
    unittest.main()
