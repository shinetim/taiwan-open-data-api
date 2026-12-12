"""Batch K failure-contract tests: every failure class, over real HTTP,
must return the canonical shape {error, code, retryable} with the
documented status — and manifest/OpenAPI must match the code."""
import json, os, pathlib, sys, threading, unittest, urllib.error, urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["DEMO_MODE"] = "1"
from app import main  # noqa: E402
BASE = os.path.join(os.path.dirname(__file__), "..")
SECRET = "s3cret-test"

class TestFailureContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old = (main.DEMO_MODE, main.CWA_API_KEY, main.PROXY_SECRET, main.ALLOW_DIRECT)
        main.DEMO_MODE, main.CWA_API_KEY = False, ""
        main.PROXY_SECRET, main.ALLOW_DIRECT = SECRET, False
        cls.server = main.BoundedThreadingHTTPServer(("127.0.0.1", 0), main.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close()
        (main.DEMO_MODE, main.CWA_API_KEY, main.PROXY_SECRET, main.ALLOW_DIRECT) = cls._old

    def call(self, path, method="GET", auth=True):
        req = urllib.request.Request(self.base + path, method=method,
            headers={"X-RapidAPI-Proxy-Secret": SECRET} if auth else {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, dict(r.headers), json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), json.loads(e.read())

    def assert_contract(self, got, status):
        code, headers, body = got
        self.assertEqual(code, status)
        self.assertEqual(body["code"], main.ERROR_CONTRACT[status]["code"])
        self.assertEqual(body["retryable"], main.ERROR_CONTRACT[status]["retryable"])
        self.assertIsInstance(body["error"], str)
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assertIn("application/json", headers.get("Content-Type", ""))

    def test_403_before_auth_even_for_unknown_path(self):
        self.assert_contract(self.call("/v1/weather/cities", auth=False), 403)
        self.assert_contract(self.call("/nope", auth=False), 403)  # no enumeration
    def test_404_after_auth_lists_endpoints(self):
        got = self.call("/nope"); self.assert_contract(got, 404)
        self.assertIn("/v1/coverage", got[2]["endpoints"])
    def test_405_json_not_html(self):
        for m in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"):
            got = self.call("/v1/coverage", method=m)
            self.assert_contract(got, 405)
            self.assertEqual(got[1].get("Allow"), "GET")
    def test_head_health_only(self):
        req = urllib.request.Request(self.base + "/v1/coverage", method="HEAD",
            headers={"X-RapidAPI-Proxy-Secret": SECRET})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 405)
        self.assertEqual(ctx.exception.headers.get("Allow"), "GET")
        with urllib.request.urlopen(self.base + "/health", timeout=5) as r:
            self.assertEqual(r.status, 200)
    def test_internal_value_error_is_500_not_400(self):
        def bug(q): raise ValueError("LEAKME internal parse detail")
        main.ROUTES["/v1/_tval"] = bug
        try:
            got = self.call("/v1/_tval"); self.assert_contract(got, 500)
            self.assertNotIn("LEAKME", json.dumps(got[2]))
        finally:
            main.ROUTES.pop("/v1/_tval", None)
    def test_400_missing_and_malformed_input(self):
        self.assert_contract(self.call("/v1/holidays/check"), 400)
        self.assert_contract(self.call("/v1/holidays/check?date=2026-02-30"), 400)
        got = self.call("/v1/fx/convert?amount=abc"); self.assert_contract(got, 400)
        self.assertEqual(got[2]["error"], "amount must be a number")
        self.assert_contract(self.call("/v1/weather/forecast?city=Atlantis"), 400)
    def test_503_not_configured_is_retryable(self):
        got = self.call("/v1/weather/forecast?city=Taipei")
        self.assert_contract(got, 503); self.assertEqual(got[2]["data_status"], "unavailable")
    def test_502_and_500_never_leak_internals(self):
        def upstream(q): raise main.UpstreamError("bad payload shape")
        def network(q): raise OSError("https://upstream.example/?key=LEAKME")
        def bug(q): raise RuntimeError("LEAKME stack detail")
        main.ROUTES.update({"/v1/_t502": upstream, "/v1/_tnet": network, "/v1/_t500": bug})
        try:
            self.assert_contract(self.call("/v1/_t502"), 502)
            got = self.call("/v1/_tnet"); self.assert_contract(got, 502)
            self.assertNotIn("LEAKME", json.dumps(got[2]))
            got = self.call("/v1/_t500"); self.assert_contract(got, 500)
            self.assertNotIn("LEAKME", json.dumps(got[2]))
        finally:
            for k in ("/v1/_t502", "/v1/_tnet", "/v1/_t500"): main.ROUTES.pop(k, None)

class TestManifestSync(unittest.TestCase):
    def test_manifest_openapi_code_agree(self):
        manifest = json.loads(pathlib.Path(BASE,"api-manifest.json").read_text())
        spec = json.loads(pathlib.Path(BASE,"openapi.json").read_text())
        self.assertEqual(manifest["version"], main.API_VERSION)
        self.assertEqual(spec["info"]["version"], main.API_VERSION)
        paths = sorted(p for p in main.ROUTES if p != "/health")
        self.assertEqual(sorted(e["path"] for e in manifest["endpoints"]), paths)
        self.assertEqual(sorted(spec["paths"]), paths)
        for e in manifest["endpoints"]:
            self.assertEqual(e["error_statuses"], main.ENDPOINT_ERRORS[e["path"]])
            documented = sorted(int(s) for s in spec["paths"][e["path"]]["get"]["responses"])
            self.assertEqual(documented, [200] + e["error_statuses"], e["path"])
        self.assertEqual({int(k): v for k, v in manifest["error_contract"].items()},
                         main.ERROR_CONTRACT)
        self.assertEqual(spec["components"]["schemas"]["Error"]["required"],
                         ["error", "code", "retryable"])

if __name__ == "__main__":
    unittest.main()
