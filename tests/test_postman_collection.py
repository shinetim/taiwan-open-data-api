"""Batch Z: Postman collection parity + secret hygiene (offline, no quota).

Complaints guarded: shared collections leak keys; examples drift from the
API; running everything burns quota without warning.
"""
import json, os, re, subprocess, sys, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PM = os.path.join(ROOT, "examples", "postman")

def load(name):
    return json.load(open(os.path.join(PM, name)))

class PostmanCollection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.load(open(os.path.join(ROOT, "api-manifest.json")))
        cls.openapi = json.load(open(os.path.join(ROOT, "openapi.json")))
        cls.col = load("taiwan-open-data.postman_collection.json")
        cls.env = load("taiwan-open-data.postman_environment.json")
        cls.items = [it for folder in cls.col["item"] for it in folder["item"]]

    def test_generated_files_are_fresh(self):
        before = {f: open(os.path.join(PM, f), "rb").read()
                  for f in os.listdir(PM) if f.endswith(".json")}
        subprocess.run([sys.executable, os.path.join(ROOT, "tools/build_postman.py")],
                       check=True, capture_output=True)
        for f, data in before.items():
            self.assertEqual(open(os.path.join(PM, f), "rb").read(), data, f)

    def test_all_endpoints_exactly_once_coverage_first(self):
        paths = ["/" + "/".join(it["request"]["url"]["path"]) for it in self.items]
        self.assertEqual(sorted(paths),
                         sorted(e["path"] for e in self.manifest["endpoints"]))
        self.assertEqual(len(paths), len(set(paths)))
        self.assertEqual(paths[0], "/v1/coverage")
        self.assertTrue(all(it["request"]["method"] == "GET" for it in self.items))

    def test_params_match_openapi(self):
        for it in self.items:
            path = "/" + "/".join(it["request"]["url"]["path"])
            spec = {p["name"]: p for p in
                    self.openapi["paths"][path]["get"].get("parameters", [])}
            got = {q["key"]: q for q in it["request"]["url"]["query"]}
            self.assertEqual(set(got), set(spec), path)
            for name, p in spec.items():
                if p.get("required"):
                    self.assertFalse(got[name]["disabled"], (path, name))
                    self.assertTrue(got[name]["value"], (path, name))

    def test_no_secret_anywhere_key_is_reference_only(self):
        blob = json.dumps(self.col) + json.dumps(self.env)
        self.assertIn("{{rapidApiKey}}", blob)
        self.assertNotRegex(blob, r"(?i)(x-rapidapi-key|rapidapikey)[\"']?\s*[:=]\s*[\"'][A-Za-z0-9]{16,}")
        self.assertNotIn("YOUR_KEY", blob)
        col_var = {v["key"]: v["value"] for v in self.col["variable"]}
        self.assertEqual(col_var["rapidApiKey"], "")
        env_var = {v["key"]: v for v in self.env["values"]}
        self.assertEqual(env_var["rapidApiKey"]["value"], "")
        self.assertEqual(env_var["rapidApiKey"]["type"], "secret")
        auth = {a["key"]: a["value"] for a in self.col["auth"]["apikey"]}
        self.assertEqual(auth, {"key": "X-RapidAPI-Key",
                                "value": "{{rapidApiKey}}", "in": "header"})

    def test_quota_and_cold_start_warnings_present(self):
        text = self.col["info"]["description"] + open(
            os.path.join(PM, "README.md")).read()
        for needle in ["ten requests", "Current value", "Initial",
                       "90 s", "cold start", "Do not press"]:
            self.assertIn(needle, text)
        for it in self.items:
            self.assertIn("quota", it["request"]["description"])

    def test_scripts_guard_and_name_errors_without_sending(self):
        for it in self.items:
            path = "/" + "/".join(it["request"]["url"]["path"])
            scripts = {e["listen"]: "\n".join(e["script"]["exec"])
                       for e in it["event"]}
            self.assertIn("skipRequest", scripts["prerequest"])
            self.assertIn("attribution", scripts["test"])
            self.assertIn("retryable", scripts["test"])
            self.assertIn("example succeeds (HTTP 200)", scripts["test"])
            raw = it["request"]["url"]["raw"]
            for q in it["request"]["url"]["query"]:
                pair = f"{q['key']}={q['value']}"
                if q["disabled"]:
                    self.assertNotIn(pair, raw, (path, q["key"]))
                else:
                    self.assertIn(pair, raw, (path, q["key"]))
            self.assertNotIn("pm.sendRequest", json.dumps(scripts))

    def test_version_matches_manifest(self):
        self.assertIn(self.manifest["version"], self.col["info"]["name"])

if __name__ == "__main__":
    unittest.main()
