"""Batch AF: rate-limit guide must match listing numbers + SDK fields.

Offline text contract: the guide is only premium if its plan
figures, header names and SDK field names cannot drift from the
listing copy and the example clients.
"""
import os
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def read(rel):
    with open(os.path.join(ROOT, rel)) as fh:
        return fh.read()


class RateLimitGuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guide = read("docs/rate-limits-and-quota.md")
        cls.listing = read("listing-copy.md")

    def test_plan_figures_match_listing(self):
        for figure in ("100", "5,000", "50,000", "500,000",
                       "US$0.002", "US$0.001", "US$0.0005",
                       "5 requests/second"):
            self.assertIn(figure, self.guide, figure)
        for figure in ("100 req/mo", "5,000 req/mo", "50,000 req/mo",
                       "500,000 req/mo", "5 req/sec"):
            self.assertIn(figure, self.listing, figure)

    def test_headers_and_sdk_fields_named(self):
        for name in ("x-ratelimit-requests-limit",
                     "x-ratelimit-requests-remaining",
                     "x-ratelimit-requests-reset",
                     "x-ratelimit-remaining", "Retry-After",
                     "retry_after", "retryAfter", "last_rate_limit",
                     "lastRateLimit"):
            self.assertIn(name, self.guide, name)
        py = read("examples/sdk/taiwan_open_data.py")
        js = read("examples/sdk/taiwan-open-data.mjs")
        self.assertIn("retry_after", py)
        self.assertIn("last_rate_limit", py)
        self.assertIn("retryAfter", js)
        self.assertIn("lastRateLimit", js)

    def test_honest_scoping_present(self):
        # Gateway enforces; headers/dashboard win; quota != retry.
        for phrase in ("cannot cap your overage",
                       "header/dashboard wins",
                       "Never** sleep-retry",
                       "One retry layer only",
                       "jitter"):
            self.assertIn(phrase, self.guide, phrase)

    def test_linked_from_entry_points(self):
        for rel in ("docs/quickstart.md", "docs/status-and-support.md",
                    "listing-copy.md", "examples/README.md"):
            self.assertIn("rate-limits-and-quota", read(rel), rel)


if __name__ == "__main__":
    unittest.main()
