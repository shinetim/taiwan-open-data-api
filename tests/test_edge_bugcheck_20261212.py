"""Edge bug-check 2026-12-12 regressions: caller/upstream boundary
inputs that used to return 500 (or silently default / leak) must map
to the documented 400/502/503 contract. Local only; upstream mocked."""
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["DEMO_MODE"] = "1"

from app import main  # noqa: E402


class TestCallerEdges(unittest.TestCase):
    def test_huge_days_is_400_not_500(self):
        for raw in ("9" * 5000, "0" * 5000 + "1", "-" + "9" * 5000):
            with self.assertRaises(main.InvalidRequest):
                main.ROUTES["/v1/workdays/add"](
                    {"date": ["2026-01-05"], "days": [raw]})

    def test_fx_huge_int_amount_is_400_not_overflow(self):
        with self.assertRaises(main.InvalidRequest):
            main.fx_convert(10 ** 400, "USD", "TWD")


class TestUpstreamEdges(unittest.TestCase):
    def test_cwa_records_not_object_is_502(self):
        for records in ("x", 123, ["location"]):
            with self.assertRaises(main.UpstreamError):
                main.validate_cwa_payload(
                    {"success": "true", "records": records})
            with self.assertRaises(main.UpstreamError):
                main.parse_cwa_forecast({"records": records}, "Taipei")

    def test_cwa_huge_numeric_parameter_is_502(self):
        payload = {"records": {"location": [{
            "locationName": "臺北市",
            "weatherElement": [{"elementName": "MinT", "time": [{
                "startTime": "2026-12-12 12:00:00",
                "endTime": "2026-12-12 18:00:00",
                "parameter": {"parameterName": "9" * 5000}}]}]}]}}
        with self.assertRaises(main.UpstreamError):
            main.parse_cwa_forecast(payload, "Taipei")

    def test_cwa_success_echo_is_bounded(self):
        with self.assertRaises(main.UpstreamError) as ctx:
            main.validate_cwa_payload({"success": "x" * 5000, "records": {}})
        self.assertLess(len(str(ctx.exception)), 300)

    def test_cbc_malformed_rate_rows_skipped_or_502(self):
        bad = ('<td><span>2026/12/11</span></td>'
               '<td><span>31..5</span></td>')
        with self.assertRaises(main.UpstreamError):
            main.parse_cbc_rate(bad)
        d = date.today() - timedelta(days=1)
        mixed = (bad + f'<td><span>{d:%Y/%m/%d}</span></td>'
                       '<td><span>33.008</span></td>')
        self.assertEqual(main.parse_cbc_rate(mixed)["rate"], 33.008)

    def test_cbc_deeply_nested_payload_is_502_not_recursion(self):
        payload = current = {}
        for _ in range(5000):
            current["x"] = {}
            current = current["x"]
        with self.assertRaises(main.UpstreamError):
            main.parse_cbc_rate(payload)

    def test_dgpa_csv_huge_field_is_502(self):
        text = ("西元日期,星期,是否放假,備註\n20260101,四,2,"
                + "x" * 200000 + "\n")
        with self.assertRaises(main.UpstreamError):
            main.parse_dgpa_csv(text)

    def test_dgpa_csv_error_echo_is_bounded(self):
        text = "西元日期,星期,是否放假,備註\n" + "y" * 5000 + ",四,9,note\n"
        with self.assertRaises(main.UpstreamError) as ctx:
            main.parse_dgpa_csv(text)
        self.assertLess(len(str(ctx.exception)), 300)
        with self.assertRaises(main.UpstreamError) as ctx:
            main.parse_dgpa_csv("z" * 5000 + "\n")
        self.assertLess(len(str(ctx.exception)), 300)

    def test_deeply_nested_upstream_json_is_502(self):
        orig = main._fetch_upstream
        main._fetch_upstream = lambda url, timeout, deadline: (
            b"[" * 50000 + b"]" * 50000)
        try:
            with self.assertRaises(main.UpstreamError):
                main.http_get_json("https://example.com/x")
        finally:
            main._fetch_upstream = orig

    def test_missing_fixture_does_not_leak_path(self):
        with self.assertRaises(main.ServiceUnavailable) as ctx:
            main.load_fixture("no-such-fixture.json")
        self.assertNotIn(os.path.expanduser("~"), str(ctx.exception))
        self.assertNotIn("Errno", str(ctx.exception))


class TestBlankParamsHttp(unittest.TestCase):
    """Explicitly blank != omitted: blank is 400, omitted defaults."""

    @classmethod
    def setUpClass(cls):
        cls._old = (main.DEMO_MODE, main.ALLOW_DIRECT)
        main.DEMO_MODE, main.ALLOW_DIRECT = True, True
        cls.server = main.BoundedThreadingHTTPServer(
            ("127.0.0.1", 0), main.Handler)
        threading.Thread(target=cls.server.serve_forever,
                         daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        main.DEMO_MODE, main.ALLOW_DIRECT = cls._old

    def call(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_blank_params_are_400(self):
        for path in ("/v1/weather/forecast?city=",
                     "/v1/holidays?year=",
                     "/v1/holidays/next?from=",
                     "/v1/workdays/add?date=2026-01-05&days=",
                     "/v1/fx/convert?amount=100&from=&to=",
                     "/v1/fx/convert?amount=",
                     "/v1/holidays/check?date="):
            status, body = self.call(path)
            self.assertEqual(status, 400, path)
            self.assertEqual(body["code"], "invalid_request", path)

    def test_omitted_params_still_default(self):
        status, body = self.call("/v1/weather/forecast")
        self.assertEqual((status, body["city_en"]), (200, "Taipei"))
        status, body = self.call("/v1/workdays/add?date=2026-01-05")
        self.assertEqual((status, body["days"]), (200, 1))
        status, _ = self.call("/v1/holidays")
        self.assertEqual(status, 200)

    def test_huge_days_over_http_is_400(self):
        status, body = self.call(
            "/v1/workdays/add?date=2026-01-05&days=" + "9" * 5000)
        self.assertEqual(status, 400)
        self.assertEqual(body["code"], "invalid_request")


if __name__ == "__main__":
    unittest.main()
