"""Batch AL: versioning guide claims locked to code (no drift/overclaim)."""
import pathlib, re, sys, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "examples"))
from app import main
import version_guard as vg

GUIDE = (ROOT / "docs/versioning-and-deprecation.md").read_text()
CHANGELOG = (ROOT / "docs/CHANGELOG.md").read_text()
QUICK = (ROOT / "docs/quickstart.md").read_text()
EXREADME = (ROOT / "examples/README.md").read_text()

class VersioningGuide(unittest.TestCase):
    def test_all_routes_v1_or_health_and_no_v2(self):
        for p in main.ROUTES:
            self.assertTrue(p == "/health" or p.startswith("/v1/"), p)
        self.assertIn("there is no `/v2` today", GUIDE)
        self.assertIn("No endpoint is currently deprecated", GUIDE)

    def test_no_deprecation_headers_claimed_or_emitted(self):
        self.assertNotIn("Deprecation", (ROOT / "app/main.py").read_text())
        self.assertIn("does **not** currently emit `Deprecation`", GUIDE)
        self.assertIn("no per-account version pinning", GUIDE)

    def test_policy_matches_changelog(self):
        for token in ("30 days", "new major path", "Breaking", "Additive"):
            self.assertIn(token, GUIDE); self.assertIn(token, CHANGELOG)
        self.assertIn("docs/versioning-and-deprecation.md", QUICK)
        self.assertIn("version_guard.py", EXREADME)

    def test_known_statuses_cover_code_literals(self):
        src = (ROOT / "app/main.py").read_text()
        # every literal the code can put in data_status (direct or via status var)
        for v in ("bundled", "official_csv", "weekends_only", "mixed",
                  "live", "stale", "demo_fixture_not_live",
                  "live_upstream_configured", "unavailable"):
            self.assertIn(f'"{v}"', src, v)
            self.assertIn(v, vg.KNOWN_DATA_STATUSES, v)

    def test_guard_behaviour(self):
        self.assertEqual(vg.classify_release_change("1.2.1", "1.2.1"), "unchanged")
        self.assertEqual(vg.classify_release_change("1.2.1", "1.3.0"), "additive_or_fix")
        self.assertEqual(vg.classify_release_change("1.2.1", "1.2.2"), "additive_or_fix")
        self.assertEqual(vg.classify_release_change("1.2.1", "2.0.0"), "major")
        self.assertEqual(vg.classify_release_change("1.2.1", "1.2.0"), "unknown")  # downgrade
        self.assertEqual(vg.classify_release_change(None, "1.2.1"), "unknown")
        self.assertEqual(vg.classify_release_change("x", "x"), "unchanged")
        self.assertTrue(vg.check_path("/v1/coverage")); self.assertTrue(vg.check_path("/health"))
        self.assertFalse(vg.check_path("/v2/coverage")); self.assertFalse(vg.check_path("junk"))
        self.assertEqual(vg.normalise_data_status("live"), "live")
        self.assertEqual(vg.normalise_data_status("future_thing"), "unknown")
        self.assertEqual(vg.normalise_data_status(None), "unknown")
        self.assertEqual(vg.normalise_data_status([]), "unknown")
        self.assertEqual(vg.normalise_data_status({}), "unknown")
        # current release parses and is major 1
        self.assertEqual(vg.parse_release(main.API_VERSION)[0], 1)

if __name__ == "__main__":
    unittest.main()
