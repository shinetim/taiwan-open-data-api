"""Batch AO: security guide claims locked to code + redactor behaviour."""
import pathlib, sys, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "examples"))
from app import main
import redact_for_logs as rl

GUIDE = (ROOT / "docs/security-and-key-handling.md").read_text()
QUICK = (ROOT / "docs/quickstart.md").read_text()
EXREADME = (ROOT / "examples/README.md").read_text()
LISTING = (ROOT / "listing-copy.md").read_text()
SRC = (ROOT / "app/main.py").read_text()

class SecurityGuide(unittest.TestCase):
    def test_no_cors_claim_matches_code(self):
        self.assertNotIn("Access-Control", SRC)
        self.assertIn("no CORS headers", GUIDE)
        self.assertIn("not a supported pattern", GUIDE)

    def test_cache_and_auth_claims_match_code(self):
        self.assertIn('"private, max-age=300"', SRC)
        self.assertIn('"no-store"', SRC)
        self.assertIn("private, max-age=300", GUIDE)
        self.assertIn("403 gateway_auth_required", GUIDE)
        self.assertFalse(main.authorized({}))
        self.assertFalse(main.authorized({"X-RapidAPI-Key": "anything"}))

    def test_header_only_and_leak_order(self):
        self.assertIn("X-RapidAPI-Key", GUIDE)
        self.assertIn("Do not\nuse that form", GUIDE)
        # rotate-first order: add new -> verify -> delete leaked
        i_add = GUIDE.index("add a new")
        i_del = GUIDE.index("Delete the leaked key")
        self.assertLess(i_add, i_del)
        self.assertIn("does not revoke", GUIDE)

    def test_linked_from_quickstart_examples_listing(self):
        self.assertIn("docs/security-and-key-handling.md", QUICK)
        self.assertIn("redact_for_logs.py", EXREADME)
        self.assertIn("security-and-key-handling", LISTING)

    def test_redact_headers(self):
        h = {"X-RapidAPI-Key": "abc", "authorization": b"Bearer x",
             "Content-Type": "application/json", "X-Custom": 3}
        out = rl.redact_headers(h)
        self.assertEqual(out["X-RapidAPI-Key"], rl.MASK)
        self.assertEqual(out["authorization"], rl.MASK)
        self.assertEqual(out["Content-Type"], "application/json")
        self.assertEqual(out["X-Custom"], 3)
        self.assertEqual(h["X-RapidAPI-Key"], "abc")  # not mutated

    def test_redact_url(self):
        u = ("https://taiwan-open-data-english-api.p.rapidapi.com"
             "/v1/holidays/check?date=2026-10-09&rapidapi-key=SECRET"
             "&date=2026-10-10&API_KEY=SECRET2&empty=")
        out = rl.redact_url(u)
        self.assertNotIn("SECRET", out)
        self.assertIn("date=2026-10-09", out)
        self.assertIn("date=2026-10-10", out)  # repeats preserved
        self.assertIn("empty=", out)
        self.assertEqual(rl.redact_url("https://x.test/v1/coverage"),
                         "https://x.test/v1/coverage")
        # userinfo masked, fragment (token carrier) dropped
        out = rl.redact_url(
            "https://user:SECRET@example.test/p?date=2026-10-09"
            "#access_token=SECRET2")
        self.assertNotIn("SECRET", out)
        self.assertIn("date=2026-10-09", out)
        self.assertNotIn("#", out)
        # bytes header names masked; unknown name types fail closed
        out = rl.redact_headers({b"X-RapidAPI-Key": b"SECRET", 7: "x"})
        self.assertEqual(out[b"X-RapidAPI-Key"], rl.MASK)
        self.assertEqual(out[7], rl.MASK)
        self.assertEqual(rl.redact_url(None), rl.MASK)
        self.assertEqual(rl.redact_url(123), rl.MASK)

if __name__ == "__main__":
    unittest.main()
