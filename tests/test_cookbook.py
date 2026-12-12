"""Batch CK: cookbook recipes must actually run (complaint: copy-paste
examples that don't run / no real-world recipes). Every recipe, both
languages, is executed against a local demo server (fixtures only,
no network, no quota) and its decision output + quota claim pinned.
Error paths: unknown-year delivery makes no promise; FX caveat and
demo warning are printed, never hidden."""
import os
import shutil
import tempfile
import subprocess
import sys
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("DEMO_MODE", "1")
os.environ.setdefault("ALLOW_DIRECT_ACCESS", "1")
from app import main  # noqa: E402

COOK = os.path.join(ROOT, "examples", "cookbook")
RECIPES = {  # stem -> (py, js, expected stdout markers)
    "delivery": ("delivery_promise.py", "delivery-promise.mjs",
                 ["promised 2026-12-30", "Constitution Day 2026-12-25",
                  "quota_cost: 1"]),
    "fx": ("fx_invoice_snapshot.py", "fx-invoice-snapshot.mjs",
           ["rate_date=2026-12-10", "total_twd_estimate:",
            "not the Bank of Taiwan filing rate", "quota_cost: 1"]),
    "weather": ("weather_scheduling.py", "weather-scheduling.mjs",
                ["decision: schedule in", "quota_cost: 1"]),
    "calendar": ("holiday_calendar_sync.py", "holiday-calendar-sync.mjs",
                 ["BEGIN:VCALENDAR", "END:VCALENDAR",
                  "SUMMARY:Constitution Day"]),
    "quota": ("quota_budgeting.py", "quota-budgeting.mjs",
              ["logical_calls: 4, requests_sent: 2 nominal",
               "quota_cost: 2"]),
}


class CookbookRuns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._demo, cls._direct = main.DEMO_MODE, main.ALLOW_DIRECT
        main.DEMO_MODE = main.ALLOW_DIRECT = True
        main.CACHE.clear()
        cls.hits = []
        orig = main.Handler.do_GET

        def counting(handler):
            cls.hits.append(handler.path.split("?")[0])
            return orig(handler)
        cls._orig_get = orig
        main.Handler.do_GET = counting
        cls.server = main.BoundedThreadingHTTPServer(
            ("127.0.0.1", 0), main.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()
        cls.env = {**os.environ,
                   "RAPIDAPI_BASE": f"http://127.0.0.1:{cls.port}",
                   "RAPIDAPI_KEY": "demo"}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        main.Handler.do_GET = cls._orig_get
        main.DEMO_MODE, main.ALLOW_DIRECT = cls._demo, cls._direct
        main.CACHE.clear()

    def run_recipe(self, argv):
        return subprocess.run(argv, cwd=COOK, env=self.env,
                              capture_output=True, text=True, timeout=60)

    def check(self, stem, argv):
        py, js, markers = RECIPES[stem]
        proc = self.run_recipe(argv)
        self.assertEqual(proc.returncode, 0,
                         f"{argv}: {proc.stdout} {proc.stderr}")
        for marker in markers:
            self.assertIn(marker, proc.stdout, f"{argv} lacks {marker!r}")
        return proc

    def test_python_recipes_run_against_local_demo(self):
        for stem, (py, _js, _m) in RECIPES.items():
            with self.subTest(recipe=stem):
                self.check(stem, [sys.executable, py])

    def test_javascript_recipes_run_against_local_demo(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        for stem, (_py, js, _m) in RECIPES.items():
            with self.subTest(recipe=stem):
                self.check(stem, [node, js])

    def test_quota_recipe_really_sends_two_requests(self):
        # The printed claim is measured at the server, not asserted
        # by the recipe about itself.
        self.hits.clear()
        self.check("quota", [sys.executable, "quota_budgeting.py"])
        self.assertEqual(sorted(self.hits),
                         ["/v1/coverage", "/v1/holidays/check"])

    def test_delivery_unknown_year_makes_no_promise(self):
        proc = self.run_recipe([sys.executable, "delivery_promise.py",
                                "2099-12-24", "3"])
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("no promise made", proc.stderr)
        self.assertIn("code=service_unavailable", proc.stderr)
        self.assertNotIn("promised", proc.stdout)

    def test_fx_demo_rate_is_flagged_never_silent(self):
        proc = self.check("fx", [sys.executable,
                                 "fx_invoice_snapshot.py", "100"])
        self.assertIn("demo fixture rate", proc.stderr)
        self.assertIn("data_status=demo_fixture_not_live", proc.stdout)

    def test_calendar_ics_shape_and_unique_uids(self):
        proc = self.check("calendar",
                          [sys.executable, "holiday_calendar_sync.py"])
        raw = subprocess.run(
            [sys.executable, "holiday_calendar_sync.py"], cwd=COOK,
            env=self.env, capture_output=True, timeout=60).stdout
        self.assertIn(b"\r\n", raw)  # RFC 5545 CRLF (text mode hides it)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        uids = [ln for ln in proc.stdout.splitlines()
                if ln.startswith("UID:")]
        self.assertTrue(uids)
        self.assertEqual(len(uids), len(set(uids)), "duplicate UIDs")
        self.assertIn("quota_cost: 1", proc.stderr)

    def test_calendar_unknown_year_aborts_without_output(self):
        proc = self.run_recipe([sys.executable,
                                "holiday_calendar_sync.py", "2099"])
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertNotIn("BEGIN:VCALENDAR", proc.stdout)
        self.assertIn("calendar unchanged", proc.stderr)

    def test_cookbook_doc_names_every_recipe_and_quota(self):
        with open(os.path.join(ROOT, "docs", "cookbook.md")) as fh:
            doc = fh.read()
        for py, js, _m in RECIPES.values():
            self.assertIn(py, doc)
            self.assertIn(js, doc)
        self.assertIn("Bank of Taiwan", doc)  # honest FX caveat
        self.assertIn("RAPIDAPI_BASE=http://127.0.0.1:8080", doc)

    def test_calendar_outfile_atomic_and_preserved_on_failure(self):
        # Sol P1: a failed sync must not truncate the existing file
        # (shell `>` would; the recipe's outfile write is atomic).
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "tw.ics")
            with open(out, "w") as fh:
                fh.write("EXISTING CALENDAR")
            proc = self.run_recipe(
                [sys.executable, "holiday_calendar_sync.py",
                 "2099", out])
            self.assertEqual(proc.returncode, 2)
            with open(out) as fh:
                self.assertEqual(fh.read(), "EXISTING CALENDAR")
            proc = self.run_recipe(
                [sys.executable, "holiday_calendar_sync.py",
                 "2026", out])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(out, encoding="utf-8") as fh:
                body = fh.read()
            self.assertIn("BEGIN:VCALENDAR", body)
            self.assertIn("(LOCAL DEMO)", body)  # demo provenance
            self.assertEqual(os.listdir(td), ["tw.ics"])  # no temp left

    def test_fx_python_js_rounding_parity(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        amounts = ["0.01", "349.99", "123456.78", "999999999999"]
        totals = []
        for argv in ([sys.executable, "fx_invoice_snapshot.py"],
                     [node, "fx-invoice-snapshot.mjs"]):
            proc = self.run_recipe(argv + amounts)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            totals.append([ln for ln in proc.stdout.splitlines()
                           if ln.startswith("total_twd_estimate")])
        self.assertEqual(totals[0], totals[1])

    def test_quota_js_also_sends_two_requests(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        self.hits.clear()
        self.check("quota", [node, "quota-budgeting.mjs"])
        self.assertEqual(sorted(self.hits),
                         ["/v1/coverage", "/v1/holidays/check"])


if __name__ == "__main__":
    unittest.main()
