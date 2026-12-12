"""Batch T: changelog/status honesty guards (docs cannot drift or overclaim)."""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CHANGELOG = (ROOT / "docs/CHANGELOG.md").read_text()
STATUS = (ROOT / "docs/status-and-support.md").read_text()
QUICKSTART = (ROOT / "docs/quickstart.md").read_text()
LISTING = (ROOT / "listing-copy.md").read_text()
PUBLIC = (ROOT / "docs/public-changelog.md").read_text()
OBS = (ROOT / "docs/observability-and-debugging.md").read_text()


class ChangelogStatus(unittest.TestCase):
    def test_current_version_has_labelled_entry(self):
        version = json.loads((ROOT / "api-manifest.json").read_text())["version"]
        self.assertIn(f"## [{version}]", CHANGELOG)
        for label in ("**Breaking**", "**Additive**", "**Fix**"):
            self.assertIn(label, CHANGELOG)
        self.assertIn("30 days", CHANGELOG)  # breaking-change notice policy

    def test_no_fake_status_claims(self):
        for doc in (CHANGELOG, STATUS, QUICKSTART, LISTING):
            self.assertIsNone(re.search(r"99\.\d+\s*%\s*uptime", doc, re.I))
            self.assertNotIn("status page is live", doc.lower())
        self.assertIn("no separate status page", STATUS.lower())
        self.assertIn("no SLA", STATUS)

    def test_status_signals_state_limits(self):
        for token in ("/health", "/v1/coverage", "last_refresh: null",
                      "counts against your RapidAPI quota", "never your API key"):
            self.assertIn(token, STATUS)

    def test_docs_cross_linked(self):
        self.assertIn("docs/CHANGELOG.md", QUICKSTART)
        self.assertIn("docs/status-and-support.md", QUICKSTART)


    def test_public_changelog_honest_dates(self):  # Batch CQ
        self.assertIn("NOT yet", PUBLIC)
        self.assertIn("not yet deployed", PUBLIC)
        self.assertIn("deploy date not recorded", PUBLIC)
        self.assertIn("at least 30 days", PUBLIC)
        self.assertIn("no SLA", PUBLIC)

    def test_no_reply_time_promise_anywhere(self):  # BF claims register
        for doc in (STATUS, OBS, LISTING, PUBLIC):
            self.assertIsNone(re.search(r"within \d+ business days", doc, re.I))
        self.assertIn("no reply-time", STATUS)
        self.assertIn("Support boundaries", STATUS)

    def test_communication_templates_present(self):  # Batch CQ
        for token in ("Degraded upstream", "Stale data being served",
                      "Quota / rate-limit confusion", "Breaking-change",
                      "Resolved", "never ask for your API key"):
            self.assertIn(token, STATUS)


if __name__ == "__main__":
    unittest.main()
