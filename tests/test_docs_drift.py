"""Batch AW: docs-drift guard. The checker must pass on the real tree
and must FAIL on mutated copies (a guard that cannot fail is decor)."""
import os, shutil, subprocess, sys, tempfile, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(root):
    return subprocess.run([sys.executable, "tools/check_docs_drift.py"],
                          cwd=root, capture_output=True, text=True)

class DocsDrift(unittest.TestCase):
    def test_real_tree_has_no_drift(self):
        r = run(ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("no docs drift", r.stdout)

    def mutated(self, rel, old, new):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        dst = os.path.join(tmp, "api")
        shutil.copytree(ROOT, dst, ignore=shutil.ignore_patterns(
            "__pycache__", "*.zip", "*.pyc"))
        path = os.path.join(dst, rel)
        text = open(path, encoding="utf-8").read()
        self.assertIn(old, text, f"mutation anchor missing in {rel}")
        open(path, "w", encoding="utf-8").write(text.replace(old, new, 1))
        return run(dst)

    def test_listing_endpoint_rename_is_caught(self):
        r = self.mutated("listing-copy.md",
                         "| GET /v1/weather/cities |",
                         "| GET /v1/weather/towns |")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("listing-copy.md", r.stdout)

    def test_sdk_param_rename_is_caught(self):
        r = self.mutated("examples/sdk/taiwan_open_data.py",
                         '{"city": city}', '{"town": city}')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("taiwan_open_data.py", r.stdout)

    def test_openapi_error_code_rename_is_caught(self):
        r = self.mutated("openapi.json",
                         "upstream_unavailable —", "upstream_down —")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("openapi.json", r.stdout)

    def test_version_stamp_drift_is_caught(self):
        r = self.mutated("docs/quickstart.md", '"version": "1.2.1"',
                         '"version": "9.9.9"')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("quickstart", r.stdout)

    def test_listing_table_row_deletion_is_caught(self):
        # Endpoint still mentioned elsewhere in listing; only the
        # table-completeness check can catch this (sol P3).
        r = self.mutated("listing-copy.md",
                         "| GET /v1/weather/cities | — | The 22 supported counties/cities (English names) |\n",
                         "")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("endpoint table", r.stdout)

    def test_manifest_contract_deletion_is_caught(self):
        r = self.mutated("api-manifest.json", '"404": {', '"499": {')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("error_contract", r.stdout)

    def test_feature_field_undocumented_is_caught(self):
        # Batch BY: renaming holidays_skipped in the listing only must
        # fail (field promised by code/OpenAPI, invisible to buyers).
        r = self.mutated("listing-copy.md",
                         "`holidays_skipped`/`days_off_skipped` explanation",
                         "explanation")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("holidays_skipped", r.stdout)

    def test_postman_method_change_is_caught(self):
        r = self.mutated(
            "examples/postman/taiwan-open-data.postman_collection.json",
            '"method": "GET"', '"method": "POST"')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("method != GET", r.stdout)

if __name__ == "__main__":
    unittest.main()
