"""Batch Q: documented examples must match real response shapes.

Complaint: API examples drift from the service (missing fields, stale
version, shapes that differ demo vs live), so copy-pasted client code
breaks. These tests run every endpoint against local fixtures (no
network) and pin: quickstart JSON examples, listing example keys,
OpenAPI 200 schemas, and demo/live shape parity.
"""
import json
import os
import re
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DEMO_MODE", "1")
from app import main  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALLS = {
    "/v1/coverage": {},
    "/v1/holidays": {"year": ["2026"]},
    "/v1/holidays/check": {"date": ["2026-10-09"]},
    "/v1/holidays/next": {"from": ["2026-12-11"]},
    "/v1/workdays/count": {"from": ["2026-12-21"], "to": ["2026-12-27"]},
    "/v1/workdays/add": {"date": ["2026-12-24"], "days": ["1"]},
    "/v1/weather/forecast": {"city": ["Taipei"]},
    "/v1/weather/cities": {},
    "/v1/fx/usd-twd": {},
    "/v1/fx/convert": {"amount": ["100"], "from": ["USD"], "to": ["TWD"]},
}


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


class ExampleShapes(unittest.TestCase):
    def setUp(self):
        self._demo = main.DEMO_MODE
        main.DEMO_MODE = True          # fixtures only, never network
        main.CACHE.clear()             # coverage last_refresh = null
        self.bodies = {}
        for path, query in CALLS.items():
            status, body = main.ROUTES[path](query)
            self.assertEqual(status, 200, path)
            self.bodies[path] = body

    def tearDown(self):
        main.DEMO_MODE = self._demo
        main.CACHE.clear()

    def test_quickstart_json_examples_match_real_responses(self):
        blocks = re.findall(r"```json\n(.*?)```",
                            read("docs", "quickstart.md"), re.S)
        self.assertEqual(len(blocks), 2, "coverage + holidays/check")
        coverage_ex, check_ex = (json.loads(b) for b in blocks)
        # Trimmed coverage example: every shown key/value must be real.
        self.assert_subset(coverage_ex, self.bodies["/v1/coverage"])
        # Complete holidays/check example: exact, attribution included.
        self.assertEqual(check_ex, self.bodies["/v1/holidays/check"])

    def assert_subset(self, shown, real, where=""):
        if isinstance(shown, dict):
            self.assertIsInstance(real, dict, where)
            for key, value in shown.items():
                self.assertIn(key, real, f"{where}.{key}")
                self.assert_subset(value, real[key], f"{where}.{key}")
        else:
            self.assertEqual(shown, real, where)

    def test_version_agrees_everywhere(self):
        manifest = json.loads(read("api-manifest.json"))
        spec = json.loads(read("openapi.json"))
        self.assertEqual(manifest["version"], main.API_VERSION)
        self.assertEqual(spec["info"]["version"], main.API_VERSION)
        self.assertEqual(self.bodies["/v1/coverage"]["version"],
                         main.API_VERSION)
        for doc in (read("docs", "quickstart.md"), read("listing-copy.md")):
            self.assertIn(f'"version": "{main.API_VERSION}"', doc.replace(
                '"version":"', '"version": "'))

    def test_every_v1_data_response_has_attribution(self):
        for path, body in self.bodies.items():
            self.assertIn("attribution", body, path)

    def test_weather_fx_freshness_trio_always_present(self):
        for path in ("/v1/weather/forecast", "/v1/fx/usd-twd",
                     "/v1/fx/convert"):
            for field in ("data_status", "cache_status", "fetched_at"):
                self.assertIn(field, self.bodies[path], (path, field))
            self.assertEqual(self.bodies[path]["cache_status"],
                             "demo_fixture", path)

    def test_openapi_200_schemas_match_real_shapes(self):
        spec = json.loads(read("openapi.json"))
        self.assertEqual(sorted(spec["paths"]), sorted(CALLS))
        for path, body in self.bodies.items():
            schema = (spec["paths"][path]["get"]["responses"]["200"]
                      ["content"]["application/json"]["schema"])
            self.assert_schema_keys(schema, body, path)

    def assert_schema_keys(self, schema, body, where):
        # Type + nullability, not just key names (sol Batch Q P2).
        declared = schema.get("type")
        if declared:
            types = declared if isinstance(declared, list) else [declared]
            actual = ("null" if body is None else
                      "boolean" if isinstance(body, bool) else
                      "integer" if isinstance(body, int) else
                      "number" if isinstance(body, float) else
                      "string" if isinstance(body, str) else
                      "array" if isinstance(body, list) else "object")
            ok = actual in types or (actual == "integer"
                                     and "number" in types)
            self.assertTrue(ok, f"{where}: {actual} not in {types}")
        if isinstance(body, dict):
            if "additionalProperties" in schema:
                for key, value in body.items():
                    self.assert_schema_keys(schema["additionalProperties"],
                                            value, f"{where}.{key}")
                return
            self.assertIn("properties", schema, where)
            self.assertEqual(set(schema["properties"]), set(body), where)
            self.assertEqual(set(schema.get("required", [])), set(body),
                             where)
            for key, value in body.items():
                self.assert_schema_keys(schema["properties"][key], value,
                                        f"{where}.{key}")
        elif isinstance(body, list):
            self.assertIn("items", schema, where)
            for i, value in enumerate(body):
                self.assert_schema_keys(schema["items"], value,
                                        f"{where}[{i}]")

    def test_listing_example_keys_are_real_and_labelled_trimmed(self):
        listing = read("listing-copy.md")
        self.assertIn("trimmed", listing.split("## Docs examples")[1][:120])
        section = listing.split("## Docs examples")[1].split("## FAQ")[0]
        shown_keys = set(re.findall(r'"([a-z_]+)":', section))
        real_keys = set()
        def collect(obj):
            if isinstance(obj, dict):
                real_keys.update(obj)
                for value in obj.values():
                    collect(value)
            elif isinstance(obj, list):
                for value in obj:
                    collect(value)
        for body in self.bodies.values():
            collect(body)
        self.assertEqual(shown_keys - real_keys, set())

    def test_error_example_shape(self):
        quickstart = read("docs", "quickstart.md")
        self.assertIn('{"error": "...", "code": "...", "retryable": false}',
                      quickstart)
        body = main.error_body(400, "x")
        self.assertEqual(set(body), {"error", "code", "retryable"})

    def test_live_shape_equals_demo_shape(self):
        """Weather/FX key sets must not change demo -> live."""
        demo_weather = set(self.bodies["/v1/weather/forecast"])
        demo_fx = set(self.bodies["/v1/fx/usd-twd"])
        demo_convert = set(self.bodies["/v1/fx/convert"])
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        payload = {"success": "true", "records": {"location": [{
            "locationName": zh,
            "weatherElement": [
                {"elementName": name, "time": [{
                    "startTime": f"{tomorrow} 00:00:00",
                    "endTime": f"{tomorrow} 12:00:00",
                    "parameter": {"parameterName": value}}]}
                for name, value in (("Wx", "多雲"), ("PoP", "10"),
                                    ("MinT", "19"), ("MaxT", "24"))]}
            for zh in main.CITY_EN_TO_ZH.values()]}}
        old = (main.DEMO_MODE, main.CWA_API_KEY,
               main.http_get_json, main.http_get_text)
        try:
            main.DEMO_MODE = False
            main.CWA_API_KEY = "test-only"
            main.http_get_json = lambda url, timeout=10: payload
            today = date.today()
            main.http_get_text = lambda url, timeout=10: (
                f"<td><span>{today:%Y/%m/%d}</span></td>"
                "<td><span>33.008</span></td>")
            main.CACHE.clear()
            st_w, live_weather = main.ROUTES["/v1/weather/forecast"](
                {"city": ["Taipei"]})
            st_f, live_fx = main.ROUTES["/v1/fx/usd-twd"]({})
            st_c, live_convert = main.ROUTES["/v1/fx/convert"](
                {"amount": ["100"], "from": ["USD"], "to": ["TWD"]})
            self.assertEqual((st_w, st_f, st_c), (200, 200, 200))
            # Second calls are cache hits with the same shape.
            hit_weather = main.ROUTES["/v1/weather/forecast"](
                {"city": ["Taipei"]})[1]
            hit_fx = main.ROUTES["/v1/fx/usd-twd"]({})[1]
            self.assertEqual(hit_weather["cache_status"], "hit")
            self.assertEqual(hit_fx["cache_status"], "hit")
            self.assertEqual(set(hit_weather), set(live_weather))
            self.assertEqual(set(hit_fx), set(live_fx))
        finally:
            (main.DEMO_MODE, main.CWA_API_KEY,
             main.http_get_json, main.http_get_text) = old
            main.CACHE.clear()
        self.assertEqual(set(live_weather), demo_weather)
        self.assertEqual(set(live_fx), demo_fx)
        self.assertEqual(set(live_convert), demo_convert)
        self.assertIn(live_weather["cache_status"], ("hit", "miss", "stale"))
        self.assertIn(live_fx["cache_status"], ("hit", "miss", "stale"))
        self.assertIn(live_convert["cache_status"], ("hit", "miss", "stale"))
        demo_period = self.bodies["/v1/weather/forecast"]["forecast_periods"][0]
        self.assertEqual(set(live_weather["forecast_periods"][0]),
                         set(demo_period))


if __name__ == "__main__":
    unittest.main()
