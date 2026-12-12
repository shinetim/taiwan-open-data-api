"""Tests with fixture data. Run: python3 -m pytest tests/  (or unittest)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["DEMO_MODE"] = "1"

from app import main  # noqa: E402


class TestHolidays(unittest.TestCase):
    def test_bundled_2026(self):
        out = main.holidays_for_year(2026)
        names = [h["name_en"] for h in out["holidays"]]
        self.assertIn("National Day (observed)", names)
        self.assertEqual(len(out["holidays"]), 21)  # incl. 5 weekend named days

    def test_check_holiday_and_workday(self):
        self.assertTrue(main.holiday_check("2026-01-01")["is_holiday"])
        self.assertFalse(main.holiday_check("2026-01-05")["is_holiday"])  # Monday
        self.assertTrue(main.holiday_check("2026-01-03")["is_holiday"])   # Saturday

    def test_next_holiday(self):
        out = main.next_holiday("2026-12-11")
        self.assertEqual(out["next_holiday"]["date"], "2026-12-25")

    def test_parse_dgpa_csv(self):
        csv_text = ("西元日期,星期,是否放假,備註\n"
                    "20260101,四,2,元旦\n20260105,一,0,\n20260214,六,0,補行上班\n")
        days = main.parse_dgpa_csv(csv_text)
        self.assertTrue(days["2026-01-01"]["is_holiday"])
        self.assertEqual(days["2026-01-01"]["name_en"], "New Year's Day")
        self.assertTrue(days["2026-02-14"]["is_makeup_workday"])


class TestWeather(unittest.TestCase):
    def test_parse_fixture(self):
        out = main.weather_forecast("Taipei")
        self.assertEqual(out["city_zh"], "臺北市")
        first = out["forecast_periods"][0]
        self.assertEqual(first["precipitation_probability_percent"], 10)
        self.assertEqual(first["max_temperature_c"], 24)
        self.assertEqual(out["data_status"], "demo_fixture_not_live")

    def test_unknown_city(self):
        with self.assertRaises(ValueError):
            main.weather_forecast("Atlantis")


class TestFx(unittest.TestCase):
    def test_parse_and_convert(self):
        out = main.fx_usd_twd()
        self.assertEqual(out["rate"], 33.008)
        conv = main.fx_convert(100, "USD", "TWD")
        self.assertAlmostEqual(conv["result"], 3300.8, places=2)
        back = main.fx_convert(3300.8, "TWD", "USD")
        self.assertAlmostEqual(back["result"], 100.0, places=2)

    def test_bad_pair(self):
        with self.assertRaises(ValueError):
            main.fx_convert(1, "EUR", "TWD")


class TestAuthAndRoutes(unittest.TestCase):
    def test_proxy_secret(self):
        old = (main.PROXY_SECRET, main.ALLOW_DIRECT, main.DEMO_MODE)
        try:
            main.PROXY_SECRET, main.ALLOW_DIRECT, main.DEMO_MODE = "s3cret", False, False
            self.assertFalse(main.authorized({}))
            self.assertFalse(main.authorized({"X-RapidAPI-Proxy-Secret": "wrong"}))
            self.assertTrue(main.authorized({"X-RapidAPI-Proxy-Secret": "s3cret"}))
            # Fail closed: blank secret never authorizes (was: allow all)
            main.PROXY_SECRET = ""
            self.assertFalse(main.authorized({}))
            self.assertFalse(main.authorized({"X-RapidAPI-Proxy-Secret": ""}))
            # ALLOW_DIRECT alone (production) does not authorize either
            main.ALLOW_DIRECT = True
            self.assertFalse(main.authorized({}))
            # Only explicit local dev (demo + direct) bypasses
            main.DEMO_MODE = True
            self.assertTrue(main.authorized({}))
        finally:
            main.PROXY_SECRET, main.ALLOW_DIRECT, main.DEMO_MODE = old

    def test_health_route(self):
        status, body = main.ROUTES["/health"]({})
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")

    def test_cache_stale_on_error(self):
        cache = main.Cache()
        value, _, fetched = cache.get_or_fetch("k", 0, lambda: {"v": 1})
        self.assertTrue(fetched)
        def boom():
            raise RuntimeError("upstream down")
        value2, state, _ = cache.get_or_fetch(
            "k", 0, boom, max_stale_age_seconds=3600)
        self.assertEqual((value2, state), ({"v": 1}, "stale"))


if __name__ == "__main__":
    unittest.main()


class TestAuditFixes(unittest.TestCase):
    def test_stale_cbc_rejected(self):
        with self.assertRaises(ValueError):
            main.parse_cbc_rate({"dataset": [["20120531", "29.86"]]})

    def test_cbc_html_table(self):
        from datetime import date, timedelta
        d = date.today() - timedelta(days=1)
        html = (f'<td data-th="Date"><span>{d:%Y/%m/%d}</span></td>'
                f'<td data-th="NTD/USD"><span>33.008</span></td>')
        out = main.parse_cbc_rate(html)
        self.assertEqual(out["date"], d.isoformat())
        self.assertEqual(out["rate"], 33.008)

    def test_convert_rejects_nan_negative(self):
        for bad in (float("nan"), float("inf"), -1):
            with self.assertRaises(ValueError):
                main.fx_convert(bad, "USD", "TWD")


class Test2027And503(unittest.TestCase):
    def test_bundled_2027(self):
        out = main.holidays_for_year(2027)
        self.assertEqual(out["data_status"], "bundled")
        self.assertEqual(len(out["holidays"]), 24)  # 17 weekday + 7 weekend named
        # DGPA 2027: 121 days off incl. weekends, no make-up workdays
        self.assertEqual(out["holiday_count_including_weekends"], 121)
        self.assertEqual(out["makeup_workdays"], [])
        dates = [h["date"] for h in out["holidays"]]
        for d in ("2027-02-04", "2027-02-09", "2027-02-10", "2027-03-01",
                  "2027-04-06", "2027-04-30", "2027-06-09", "2027-09-15",
                  "2027-10-11", "2027-10-25", "2027-12-24", "2027-12-31"):
            self.assertIn(d, dates)

    def test_next_holiday_crosses_year(self):
        # Regression: after 2026-12-25 this used to error (no 2027 data)
        out = main.next_holiday("2026-12-26")
        self.assertEqual(out["next_holiday"]["date"], "2027-01-01")
        self.assertEqual(out["data_status"], "bundled")
        out = main.next_holiday("2027-12-25")
        self.assertEqual(out["next_holiday"]["date"], "2027-12-31")

    def test_data_status_strings(self):
        self.assertEqual(main.holidays_for_year(2026)["data_status"], "bundled")
        self.assertEqual(main.holiday_check("2027-02-09")["data_status"], "bundled")
        self.assertTrue(main.holiday_check("2027-02-09")["is_holiday"])
        # Unbundled year: honest weekends-only fallback, not "bundled"
        out = main.holidays_for_year(2028)
        self.assertEqual(out["data_status"], "weekends_only")
        self.assertEqual(out["holidays"], [])

    def test_next_holiday_beyond_coverage_is_503(self):
        with self.assertRaises(main.ServiceUnavailable):
            main.next_holiday("2027-12-31")

    def test_weather_no_key_not_demo_is_503(self):
        old_demo, old_key = main.DEMO_MODE, main.CWA_API_KEY
        try:
            main.DEMO_MODE, main.CWA_API_KEY = False, ""
            with self.assertRaises(main.ServiceUnavailable):
                main.weather_forecast("Taipei")
            # Bad input still wins over config error (400, not 503)
            with self.assertRaises(ValueError):
                main.weather_forecast("Atlantis")
        finally:
            main.DEMO_MODE, main.CWA_API_KEY = old_demo, old_key

    def test_missing_fixture_is_503(self):
        old_dir = main.FIXTURES_DIR
        try:
            main.FIXTURES_DIR = "/nonexistent-fixtures-dir"
            with self.assertRaises(main.ServiceUnavailable):
                main.weather_forecast("Taipei")  # DEMO_MODE=1 in tests
            with self.assertRaises(main.ServiceUnavailable):
                main.fx_usd_twd()
        finally:
            main.FIXTURES_DIR = old_dir

    def test_http_503_mapping(self):
        import threading
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        old = (main.DEMO_MODE, main.CWA_API_KEY, main.PROXY_SECRET, main.ALLOW_DIRECT)
        server = main.BoundedThreadingHTTPServer(("127.0.0.1", 0), main.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            main.DEMO_MODE, main.CWA_API_KEY = False, ""
            main.PROXY_SECRET, main.ALLOW_DIRECT = "s3cret", False
            url = f"http://127.0.0.1:{server.server_address[1]}/v1/weather/forecast?city=Taipei"
            req = urllib.request.Request(
                url, headers={"X-RapidAPI-Proxy-Secret": "s3cret"})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(ctx.exception.code, 503)
            body = json.loads(ctx.exception.read())
            self.assertEqual(body["data_status"], "unavailable")
            self.assertIn("CWA_API_KEY", body["error"])
        finally:
            server.shutdown(); server.server_close()
            (main.DEMO_MODE, main.CWA_API_KEY,
             main.PROXY_SECRET, main.ALLOW_DIRECT) = old


class TestCodeReviewFixes(unittest.TestCase):
    def setUp(self):
        self._old = (main.DEMO_MODE, main.CWA_API_KEY, main.PROXY_SECRET,
                     main.ALLOW_DIRECT, main.HOLIDAY_CSV_URL)
        main.CACHE.clear()

    def tearDown(self):
        (main.DEMO_MODE, main.CWA_API_KEY, main.PROXY_SECRET,
         main.ALLOW_DIRECT, main.HOLIDAY_CSV_URL) = self._old
        main.CACHE.clear()

    # --- auth / startup / cache headers / bounds -------------------------
    def test_validate_config_fail_closed(self):
        with self.assertRaises(RuntimeError):
            main.validate_config(demo_mode=False, allow_direct=False, proxy_secret="")
        with self.assertRaises(RuntimeError):
            main.validate_config(demo_mode=False, allow_direct=False, proxy_secret="  ")
        with self.assertRaises(RuntimeError):
            main.validate_config(demo_mode=False, allow_direct=True, proxy_secret="x")
        main.validate_config(demo_mode=False, allow_direct=False, proxy_secret="x")
        main.validate_config(demo_mode=True, allow_direct=True, proxy_secret="")

    def test_authorized_non_ascii_header_is_403_not_exception(self):
        main.PROXY_SECRET, main.ALLOW_DIRECT, main.DEMO_MODE = "s3cret", False, False
        self.assertFalse(main.authorized(
            {"X-RapidAPI-Proxy-Secret": "sécret-密鑰"}))

    def test_private_cache_and_health_public(self):
        import threading
        import urllib.request
        main.DEMO_MODE, main.PROXY_SECRET, main.ALLOW_DIRECT = True, "s3cret", False
        server = main.BoundedThreadingHTTPServer(("127.0.0.1", 0), main.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            req = urllib.request.Request(
                base + "/v1/weather/cities",
                headers={"X-RapidAPI-Proxy-Secret": "s3cret"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.headers["Cache-Control"],
                                 "private, max-age=300")
            with urllib.request.urlopen(base + "/health", timeout=5) as resp:
                self.assertTrue(resp.headers["Cache-Control"].startswith("public"))
            # No secret header -> 403, not data
            import urllib.error
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(base + "/v1/weather/cities", timeout=5)
            self.assertEqual(ctx.exception.code, 403)
            self.assertEqual(ctx.exception.headers["Cache-Control"], "no-store")
        finally:
            server.shutdown(); server.server_close()

    def test_bounded_server_and_socket_timeout(self):
        server = main.BoundedThreadingHTTPServer(
            ("127.0.0.1", 0), main.Handler, max_connections=2, socket_timeout=3)
        try:
            self.assertEqual(server.max_connections, 2)
            self.assertEqual(server.socket_timeout, 3)
            self.assertTrue(server.daemon_threads)
            self.assertGreater(main.Handler.timeout, 0)
        finally:
            server.server_close()

    def test_taipei_today(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        self.assertEqual(main.taipei_today(),
                         datetime.now(ZoneInfo("Asia/Taipei")).date())

    # --- cache: per-key lock, single-flight, backoff, stale bound -------
    def test_cache_per_key_lock_does_not_block_other_keys(self):
        import threading
        import time as time_mod
        cache = main.Cache()
        started = threading.Event()
        def slow():
            started.set(); time_mod.sleep(0.6); return "slow"
        t = threading.Thread(
            target=lambda: cache.get_or_fetch("a", 60, slow), daemon=True)
        t.start(); self.assertTrue(started.wait(2))
        t0 = time_mod.monotonic()
        value, state, _ = cache.get_or_fetch("b", 60, lambda: "fast")
        self.assertEqual((value, state), ("fast", "miss"))
        self.assertLess(time_mod.monotonic() - t0, 0.3)
        t.join(2)

    def test_cache_single_flight_and_failure_backoff(self):
        import threading
        import time as time_mod
        cache = main.Cache()
        calls = []
        def fetch():
            calls.append(1); time_mod.sleep(0.2); return {"v": 1}
        threads = [threading.Thread(
            target=lambda: cache.get_or_fetch("k", 60, fetch), daemon=True)
            for _ in range(5)]
        [t.start() for t in threads]; [t.join(2) for t in threads]
        self.assertEqual(len(calls), 1)
        # Failure backoff: second caller does not re-hit upstream
        cache2 = main.Cache()
        attempts = []
        def boom():
            attempts.append(1); raise RuntimeError("down")
        for _ in range(3):
            with self.assertRaises(RuntimeError):
                cache2.get_or_fetch("k", 0, boom, failure_backoff_seconds=60)
        self.assertEqual(len(attempts), 1)

    def test_cache_stale_age_bound(self):
        now = [1000.0]
        cache = main.Cache(clock=lambda: now[0])
        cache.get_or_fetch("k", 10, lambda: "v1")
        now[0] += 100  # beyond max stale age
        def boom():
            raise RuntimeError("down")
        with self.assertRaises(RuntimeError):
            cache.get_or_fetch("k", 10, boom, max_stale_age_seconds=50,
                               failure_backoff_seconds=0)
        # Within bound: stale served
        now2 = [1000.0]
        cache2 = main.Cache(clock=lambda: now2[0])
        cache2.get_or_fetch("k", 10, lambda: "v1")
        now2[0] += 30
        value, state, _ = cache2.get_or_fetch(
            "k", 10, boom, max_stale_age_seconds=50, failure_backoff_seconds=0)
        self.assertEqual((value, state), ("v1", "stale"))

    # --- holidays ---------------------------------------------------------
    def test_weekend_named_holidays_and_next(self):
        out = main.holiday_check("2026-10-10")  # Saturday
        self.assertEqual(out["name_en"], "National Day")
        self.assertTrue(out["is_holiday"]); self.assertFalse(out["is_workday"])
        nxt = main.next_holiday("2026-10-09")
        self.assertEqual(nxt["next_holiday"]["date"], "2026-10-10")
        # 2026 days off: 104 weekend + 16 weekday holidays, no double count
        self.assertEqual(
            main.holidays_for_year(2026)["holiday_count_including_weekends"], 120)

    def test_unknown_year_workday_is_null_not_assumed(self):
        out = main.holiday_check("2028-01-03")  # Monday, no data
        self.assertIsNone(out["is_workday"]); self.assertIsNone(out["is_holiday"])
        self.assertEqual(out["data_status"], "weekends_only")
        self.assertFalse(out["data_complete"])
        sat = main.holiday_check("2028-01-01")  # Saturday, may be makeup workday
        self.assertIsNone(sat["is_holiday"]); self.assertIsNone(sat["is_workday"])
        self.assertIsNone(sat["is_makeup_workday"])
        self.assertFalse(main.holidays_for_year(2028)["data_complete"])

    def test_invalid_dates_rejected_everywhere(self):
        for bad in ("2026-02-30", "2026-2-3", "20260203", "1999-01-01", "x"):
            with self.assertRaises(ValueError, msg=bad):
                main.next_holiday(bad)
            with self.assertRaises(ValueError, msg=bad):
                main.holiday_check(bad)
        with self.assertRaises(ValueError):
            main.ROUTES["/v1/holidays/next"]({"from": ["2026-02-30"]})
        with self.assertRaises(ValueError):
            main.ROUTES["/v1/holidays"]({"year": ["2026.5"]})

    def _full_year_csv(self, year):
        from datetime import date, timedelta
        rows = ["西元日期,星期,是否放假,備註"]
        d = date(year, 1, 1)
        while d.year == year:
            note = "國慶日" if (d.month, d.day) == (10, 10) else ""
            flag = "2" if d.weekday() >= 5 or note else "0"
            rows.append(f"{d:%Y%m%d},x,{flag},{note}")
            d += timedelta(days=1)
        return "\n".join(rows)

    def test_single_year_csv_does_not_break_other_years(self):
        main.DEMO_MODE = False
        main.HOLIDAY_CSV_URL = "https://example.invalid/dgpa.csv"
        orig = main.http_get_text
        main.http_get_text = lambda url, timeout=10: self._full_year_csv(2026)
        try:
            out26 = main.holidays_for_year(2026)
            self.assertEqual(out26["data_status"], "official_csv")
            self.assertIn("National Day",
                          [h["name_en"] for h in out26["holidays"]])
            out27 = main.holidays_for_year(2027)  # bundled, not empty csv
            self.assertEqual(out27["data_status"], "bundled")
            self.assertEqual(len(out27["holidays"]), 24)
            self.assertEqual(main.next_holiday("2026-12-26")
                             ["next_holiday"]["date"], "2027-01-01")
        finally:
            main.http_get_text = orig

    def test_bad_csv_rejected_before_cache(self):
        main.DEMO_MODE = False
        main.HOLIDAY_CSV_URL = "https://example.invalid/dgpa.csv"
        orig = main.http_get_text
        payloads = ["<html>error page</html>", self._full_year_csv(2026)]
        main.http_get_text = lambda url, timeout=10: payloads.pop(0)
        try:
            # Bundled fallback is labelled bundled, bad CSV not cached:
            # next call retries upstream and gets the good CSV.
            self.assertEqual(main.holidays_for_year(2026)["data_status"],
                             "bundled")
            main.CACHE.clear()  # clear failure backoff for the retry
            self.assertEqual(main.holidays_for_year(2026)["data_status"],
                             "official_csv")
        finally:
            main.http_get_text = orig
        with self.assertRaises(main.UpstreamError):
            main.parse_dgpa_csv("西元日期,星期,是否放假,備註\n20260230,x,2,\n")

    # --- weather ------------------------------------------------------------
    def _cwa_payload(self, start, end):
        locations = []
        for zh in main.CITY_EN_TO_ZH.values():
            elements = []
            for name, val in (("Wx", "晴"), ("PoP", "10"),
                              ("MinT", "19"), ("MaxT", "24"), ("CI", "舒適")):
                elements.append({"elementName": name, "time": [{
                    "startTime": start, "endTime": end,
                    "parameter": {"parameterName": val}}]})
            locations.append({"locationName": zh, "weatherElement": elements})
        return {"success": "true", "records": {"location": locations}}

    def test_weather_validate_before_cache_and_stale_status(self):
        from datetime import timedelta
        main.DEMO_MODE, main.CWA_API_KEY = False, "test-key"
        now = main.taipei_now()
        fmt = "%Y-%m-%d %H:%M:%S"
        good = self._cwa_payload((now - timedelta(hours=1)).strftime(fmt),
                                 (now + timedelta(hours=11)).strftime(fmt))
        orig = main.http_get_json
        responses = [{"success": "false"}, good]
        main.http_get_json = lambda url, timeout=10: responses.pop(0)
        try:
            with self.assertRaises(main.UpstreamError):
                main.weather_forecast("Taipei")  # bad payload not cached
            main.CACHE.clear()  # clear failure backoff
            out = main.weather_forecast("Taipei")
            self.assertEqual(out["data_status"], "live")
            self.assertTrue(out["fetched_at"])
            # Expire the cache entry, upstream now down -> stale, labelled
            fetched, _iso, value = main.CACHE._store["cwa-f0032"]
            main.CACHE._store["cwa-f0032"] = (fetched - 3600, _iso, value)
            def down(url, timeout=10):
                raise RuntimeError("upstream down")
            main.http_get_json = down
            out = main.weather_forecast("Taipei")
            self.assertEqual(out["data_status"], "stale")
            self.assertEqual(out["cache_status"], "stale")
            self.assertEqual(out["fetched_at"], _iso)
        finally:
            main.http_get_json = orig

    def test_weather_expired_periods_not_served(self):
        from datetime import timedelta
        now = main.taipei_now()
        fmt = "%Y-%m-%d %H:%M:%S"
        expired = self._cwa_payload(
            (now - timedelta(days=2)).strftime(fmt),
            (now - timedelta(days=1)).strftime(fmt))
        with self.assertRaises(main.UpstreamError):
            main.validate_cwa_payload(expired)
        with self.assertRaises(main.UpstreamError):
            main.validate_cwa_payload({"success": "true", "records": {}})

    # --- fx -----------------------------------------------------------------
    def test_fx_convert_metadata_overflow_and_pair_first(self):
        main.DEMO_MODE = True
        conv = main.fx_convert(100, "USD", "TWD")
        self.assertEqual(conv["data_status"], "demo_fixture_not_live")
        self.assertEqual(conv["rate_date"], "2026-12-10")
        self.assertIn("fetched_at", conv)
        with self.assertRaises(ValueError):
            main.fx_convert(1e308, "USD", "TWD")  # would overflow to inf
        # Bad pair rejected before upstream: even with no live config
        main.DEMO_MODE = False
        with self.assertRaises(ValueError) as ctx:
            main.fx_convert(1, "EUR", "TWD")
        self.assertNotIsInstance(ctx.exception, main.UpstreamError)

    def test_fx_bad_upstream_not_cached(self):
        from datetime import timedelta
        main.DEMO_MODE = False
        d = main.taipei_today() - timedelta(days=1)
        good = (f'<td><span>{d:%Y/%m/%d}</span></td>'
                f'<td><span>33.008</span></td>')
        orig = main.http_get_text
        payloads = ["<html>maintenance</html>", good]
        main.http_get_text = lambda url, timeout=10: payloads.pop(0)
        try:
            with self.assertRaises(main.UpstreamError):
                main.fx_usd_twd()
            main.CACHE.clear()
            out = main.fx_usd_twd()
            self.assertEqual(out["data_status"], "live")
            self.assertTrue(out["fetched_at"])
        finally:
            main.http_get_text = orig


class TestWorkdays(unittest.TestCase):
    def test_count_inclusive_skips_holiday_and_weekend(self):
        out = main.count_workdays("2026-12-21", "2026-12-27")
        self.assertEqual(out["workdays"], 4)  # Mon-Thu; Fri holiday
        self.assertEqual(out["days_off"], 3)
        self.assertTrue(out["data_complete"])

    def test_count_unknown_year_is_null_not_partial(self):
        out = main.count_workdays("2028-01-03", "2028-01-07")
        self.assertIsNone(out["workdays"])
        self.assertEqual(out["unknown_days"], 5)
        self.assertFalse(out["data_complete"])

    def test_count_rejects_reversed_and_oversized(self):
        with self.assertRaises(ValueError):
            main.count_workdays("2026-12-27", "2026-12-21")
        with self.assertRaises(ValueError):
            main.count_workdays("2026-01-01", "2032-01-01")

    def test_add_forward_backward_and_lunar_new_year(self):
        self.assertEqual(main.add_workdays("2026-12-24", 1)["result"],
                         "2026-12-28")
        self.assertEqual(main.add_workdays("2026-12-28", -1)["result"],
                         "2026-12-24")
        self.assertEqual(main.add_workdays("2027-02-03", 1)["result"],
                         "2027-02-11")

    def test_add_zero_and_bounds(self):
        out = main.add_workdays("2026-12-25", 0)
        self.assertEqual(out["result"], "2026-12-25")
        self.assertFalse(out["result_is_workday"])
        with self.assertRaises(ValueError):
            main.add_workdays("2026-12-24", 366)
        with self.assertRaises(ValueError):
            main.add_workdays("2026-12-24", True)

    def test_add_into_unknown_year_refuses(self):
        with self.assertRaises(main.ServiceUnavailable):
            main.add_workdays("2027-12-31", 1)

    def test_add_explains_skipped_holidays_batch_by(self):
        # 2026-12-24 Thu +1 workday: Fri Constitution Day + weekend
        # skipped, lands Mon 2026-12-28. One call explains the move.
        out = main.add_workdays("2026-12-24", 1)
        self.assertEqual(out["result"], "2026-12-28")
        self.assertEqual(out["days_off_skipped"], 3)
        self.assertEqual(out["holidays_skipped"], [
            {"date": "2026-12-25", "weekday": "Friday",
             "name_en": "Constitution Day"}])
        # Backwards: same explanation, chronological (not traversal).
        back = main.add_workdays("2026-12-28", -1)
        self.assertEqual(back["result"], "2026-12-24")
        self.assertEqual(back["days_off_skipped"], 3)
        self.assertEqual(back["holidays_skipped"],
                         out["holidays_skipped"])

    def test_add_skipped_boundaries_and_invariant_batch_by(self):
        # Start/result never listed: starting ON a holiday, +1 counts
        # only days strictly between start and result.
        out = main.add_workdays("2026-12-25", 1)
        self.assertEqual(out["result"], "2026-12-28")
        self.assertEqual(out["days_off_skipped"], 2)  # Sat+Sun only
        self.assertEqual(out["holidays_skipped"], [])
        # n=0 skips nothing, even on a holiday / in an unknown year.
        for iso in ("2026-12-25", "2028-01-01"):
            zero = main.add_workdays(iso, 0)
            self.assertEqual((zero["days_off_skipped"],
                              zero["holidays_skipped"]), (0, []))
        # Weekend named holiday is named (National Day 2026-10-10 Sat,
        # observed Fri 10-09): Thu 10-08 +1 -> Mon 10-12.
        wknd = main.add_workdays("2026-10-08", 1)
        self.assertEqual(wknd["result"], "2026-10-12")
        self.assertEqual([h["date"] for h in wknd["holidays_skipped"]],
                         ["2026-10-09", "2026-10-10"])
        self.assertEqual(wknd["days_off_skipped"], 3)
        # Invariant + chronological + named subset of skipped, across
        # signs and the Lunar New Year break.
        from datetime import date
        for iso, n in (("2026-01-01", 60), ("2027-02-03", 5),
                       ("2027-03-15", -40), ("2026-01-05", 365)):
            o = main.add_workdays(iso, n)
            span = abs((date.fromisoformat(o["result"])
                        - date.fromisoformat(iso)).days)
            self.assertEqual(span, abs(n) + o["days_off_skipped"],
                             (iso, n))
            dates = [h["date"] for h in o["holidays_skipped"]]
            self.assertEqual(dates, sorted(dates))
            self.assertLessEqual(len(dates), o["days_off_skipped"])

    def test_routes_registered(self):
        self.assertIn("/v1/workdays/count", main.ROUTES)
        self.assertIn("/v1/workdays/add", main.ROUTES)
        status, body = main.ROUTES["/v1/workdays/add"](
            {"date": ["2026-12-24"], "days": ["1"]})
        self.assertEqual((status, body["result"]), (200, "2026-12-28"))
        with self.assertRaises(ValueError):
            main.ROUTES["/v1/workdays/add"](
                {"date": ["2026-12-24"], "days": ["1.5"]})


class TestWorkdayUncertainty(unittest.TestCase):
    def test_weekend_only_range_is_not_certain(self):
        # 2028-01-01/02 = Sat/Sun; a make-up workday cannot be ruled out
        out = main.count_workdays("2028-01-01", "2028-01-02")
        self.assertIsNone(out["workdays"])
        self.assertEqual(out["unknown_days"], 2)
        self.assertFalse(out["data_complete"])

    def test_add_refuses_crossing_into_incomplete_year(self):
        with self.assertRaises(main.ServiceUnavailable):
            main.add_workdays("2027-12-30", 3)


class TestCoverage(unittest.TestCase):
    def setUp(self):
        main.CACHE.clear()
        self._saved = (main.DEMO_MODE, main.HOLIDAY_CSV_URL,
                       main.CWA_API_KEY, main.PROXY_SECRET,
                       main.http_get_text)

    def tearDown(self):
        (main.DEMO_MODE, main.HOLIDAY_CSV_URL, main.CWA_API_KEY,
         main.PROXY_SECRET, main.http_get_text) = self._saved
        main.CACHE.clear()

    def test_coverage_shape_and_bundled_years(self):
        out = main.coverage()
        self.assertEqual(out["version"], main.API_VERSION)
        self.assertIn("/v1/coverage", out["endpoints"])
        hol = out["holidays"]
        self.assertEqual(hol["bundled_years"], [2026, 2027])
        self.assertEqual(hol["authoritative_years"], [2026, 2027])
        self.assertEqual(hol["data_status_by_year"],
                         {"2026": "bundled", "2027": "bundled"})
        self.assertTrue(hol["bundled_calendar_version"])
        self.assertEqual(out["weather"]["cities"], 22)
        self.assertIn("attribution", out)
        json.dumps(out)  # must be JSON-serializable as-is

    def test_coverage_route_registered(self):
        status, body = main.ROUTES["/v1/coverage"]({})
        self.assertEqual(status, 200)
        self.assertEqual(body["holidays"]["authoritative_years"],
                         [2026, 2027])

    def test_coverage_official_csv_year_becomes_authoritative(self):
        from datetime import date, timedelta
        rows = ["西元日期,星期,是否放假,備註"]
        d = date(2028, 1, 1)
        while d.year == 2028:
            rows.append(f"{d:%Y%m%d},x,{2 if d.weekday() >= 5 else 0},")
            d += timedelta(days=1)
        main.DEMO_MODE = False
        main.HOLIDAY_CSV_URL = "https://example.invalid/cal.csv?token=SECRET"
        main.CWA_API_KEY = "CWA-SECRET-KEY"
        main.PROXY_SECRET = "PROXY-SECRET"
        main.http_get_text = lambda url: "\n".join(rows)
        out = main.coverage()
        hol = out["holidays"]
        self.assertEqual(hol["official_csv_status"], "ok")
        self.assertEqual(hol["official_csv_complete_years"], [2028])
        self.assertEqual(hol["authoritative_years"], [2026, 2027, 2028])
        self.assertEqual(hol["data_status_by_year"]["2028"], "official_csv")
        self.assertIsNotNone(hol["last_refresh"])
        blob = json.dumps(out)
        for secret in ("SECRET", "CWA-SECRET-KEY", "PROXY-SECRET",
                       "example.invalid"):
            self.assertNotIn(secret, blob)

    def test_coverage_csv_failure_degrades_not_500s(self):
        def boom(url):
            raise OSError("down: https://example.invalid/?token=SECRET")
        main.DEMO_MODE = False
        main.HOLIDAY_CSV_URL = "https://example.invalid/cal.csv?token=SECRET"
        main.http_get_text = boom
        out = main.coverage()
        hol = out["holidays"]
        self.assertEqual(hol["official_csv_status"],
                         "unavailable_bundled_fallback")
        self.assertEqual(hol["authoritative_years"], [2026, 2027])
        self.assertNotIn("SECRET", json.dumps(out))

    def test_coverage_does_not_fetch_weather_or_fx(self):
        # Freshness reporting is peek-only for weather/FX: no cache entry
        # yet -> last_refresh null, and coverage must not create one.
        out = main.coverage()
        self.assertIsNone(out["weather"]["last_refresh"])
        self.assertIsNone(out["fx"]["last_refresh"])
        self.assertIsNone(out["fx"]["cached_rate_date"])
        self.assertIsNone(main.CACHE.peek("cwa-f0032"))
        self.assertIsNone(main.CACHE.peek("cbc-closing-rate"))


class TestCoverageSolFixes(unittest.TestCase):
    def setUp(self):
        main.CACHE.clear()
        self._saved = (main.DEMO_MODE, main.HOLIDAY_CSV_URL,
                       main.PROXY_SECRET, main.ALLOW_DIRECT,
                       main.http_get_text)

    def tearDown(self):
        (main.DEMO_MODE, main.HOLIDAY_CSV_URL, main.PROXY_SECRET,
         main.ALLOW_DIRECT, main.http_get_text) = self._saved
        main.CACHE.clear()

    def _csv(self, holiday="2028-01-01"):
        from datetime import date, timedelta
        rows = ["西元日期,星期,是否放假,備註"]
        d = date(2028, 1, 1)
        while d.year == 2028:
            flag = 2 if (d.weekday() >= 5 or d.isoformat() == holiday) else 0
            rows.append(f"{d:%Y%m%d},x,{flag},")
            d += timedelta(days=1)
        return "\n".join(rows)

    def test_csv_revision_hash_tracks_content(self):
        main.DEMO_MODE = False
        main.HOLIDAY_CSV_URL = "https://example.invalid/cal.csv"
        main.http_get_text = lambda url: self._csv()
        rev1 = main.coverage()["holidays"]["official_csv_revision"]
        self.assertTrue(rev1.startswith("sha256:"))
        main.CACHE.clear()
        main.http_get_text = lambda url: self._csv(holiday="2028-06-15")
        rev2 = main.coverage()["holidays"]["official_csv_revision"]
        self.assertNotEqual(rev1, rev2)

    def test_unauthorized_coverage_403_and_never_fetches_csv(self):
        import threading
        import urllib.error
        import urllib.request
        calls = []
        main.DEMO_MODE, main.ALLOW_DIRECT = False, False
        main.PROXY_SECRET = "s3cret"
        main.HOLIDAY_CSV_URL = "https://example.invalid/cal.csv"
        main.http_get_text = lambda url: calls.append(url) or self._csv()
        server = main.BoundedThreadingHTTPServer(("127.0.0.1", 0),
                                                 main.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = (f"http://127.0.0.1:{server.server_address[1]}"
                   "/v1/coverage")
            for headers in ({}, {"X-RapidAPI-Proxy-Secret": "wrong"}):
                req = urllib.request.Request(url, headers=headers)
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req, timeout=5)
                self.assertEqual(ctx.exception.code, 403)
            self.assertEqual(calls, [])  # auth before any upstream fetch
            req = urllib.request.Request(
                url, headers={"X-RapidAPI-Proxy-Secret": "s3cret"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = json.loads(resp.read())
            self.assertEqual(body["holidays"]["authoritative_years"],
                             [2026, 2027, 2028])
        finally:
            server.shutdown(); server.server_close()


class TestStaleBoundariesBatchH(unittest.TestCase):
    """Exact stale/TTL boundaries: off-by-one here either serves expired
    data as live or 502s data the docs promise as bounded-stale."""
    def _cache_at(self, now):
        return main.Cache(clock=lambda: now[0])

    def test_ttl_boundary_is_exclusive(self):
        now = [1000.0]; cache = self._cache_at(now)
        cache.get_or_fetch("k", 10, lambda: "v1")
        now[0] += 9.999
        self.assertEqual(cache.get_or_fetch("k", 10, lambda: "v2")[1], "hit")
        now[0] += 0.001  # age == ttl exactly -> refresh, not hit
        value, state, _ = cache.get_or_fetch("k", 10, lambda: "v2")
        self.assertEqual((value, state), ("v2", "miss"))

    def test_max_stale_boundary_is_inclusive_then_rejects(self):
        for age, served in ((50.0, True), (50.001, False)):
            now = [1000.0]; cache = self._cache_at(now)
            cache.get_or_fetch("k", 10, lambda: "v1")
            now[0] += age
            def boom(): raise OSError("upstream down")
            if served:
                value, state, _ = cache.get_or_fetch(
                    "k", 10, boom, max_stale_age_seconds=50,
                    failure_backoff_seconds=0)
                self.assertEqual((value, state), ("v1", "stale"))
            else:
                with self.assertRaises(OSError):
                    cache.get_or_fetch("k", 10, boom,
                                       max_stale_age_seconds=50,
                                       failure_backoff_seconds=0)

    def test_backoff_path_respects_same_stale_bound(self):
        # Second caller inside failure-backoff must not get stale data
        # older than max_stale just because no fetch was attempted.
        now = [1000.0]; cache = self._cache_at(now)
        cache.get_or_fetch("k", 10, lambda: "v1")
        now[0] += 40
        def boom(): raise OSError("down")
        self.assertEqual(cache.get_or_fetch(
            "k", 10, boom, max_stale_age_seconds=50,
            failure_backoff_seconds=60)[1], "stale")
        now[0] += 10.001  # age 50.001, still inside backoff window
        with self.assertRaises(OSError):
            cache.get_or_fetch("k", 10, boom, max_stale_age_seconds=50,
                               failure_backoff_seconds=60)

    def test_fx_stale_day_boundaries(self):
        from datetime import date
        saved = main.taipei_today
        main.taipei_today = lambda: date(2026, 12, 11)
        try:
            html = lambda d: (f"<td><span>{d}</span></td>"
                              "<td><span>31.500</span></td>")
            self.assertEqual(main.parse_cbc_rate(html("2026/11/27"))["date"],
                             "2026-11-27")  # exactly 14d: served, dated
            with self.assertRaises(main.UpstreamError):
                main.parse_cbc_rate(html("2026/11/26"))  # 15d: rejected
            self.assertEqual(main.parse_cbc_rate(html("2026/12/11"))["date"],
                             "2026-12-11")  # today: allowed
            with self.assertRaises(main.UpstreamError):
                main.parse_cbc_rate(html("2026/12/12"))  # tomorrow: future (astra)
        finally:
            main.taipei_today = saved

    def test_weather_forecast_ending_exactly_now_is_expired(self):
        from datetime import datetime, timedelta
        import copy
        payload = main.load_fixture("cwa_forecast.json")
        template = payload["records"]["location"][0]
        payload["records"]["location"] = [
            {**copy.deepcopy(template), "locationName": zh}
            for zh in main.CITY_EN_TO_ZH.values()]
        ends = [main._parse_cwa_time(t["endTime"])
                for loc in payload["records"]["location"]
                for el in loc["weatherElement"] for t in el["time"]]
        latest = max(ends)
        with self.assertRaises(main.UpstreamError):
            main.validate_cwa_payload(payload, now=latest)
        main.validate_cwa_payload(payload, now=latest - timedelta(seconds=1))

    def test_coverage_reports_stale_csv_then_unavailable_past_bound(self):
        import time as _time
        saved = (main.DEMO_MODE, main.HOLIDAY_CSV_URL, main.http_get_text)
        try:
            main.DEMO_MODE = False
            main.HOLIDAY_CSV_URL = "https://example.invalid/cal.csv"
            main.http_get_text = lambda url: (_ for _ in ()).throw(
                OSError("down"))
            days = {}
            from datetime import date, timedelta
            d = date(2028, 1, 1)
            while d.year == 2028:
                days[d.isoformat()] = {"is_holiday": d.weekday() >= 5,
                                       "is_makeup_workday": False,
                                       "name_zh": "", "name_en": ""}
                d += timedelta(days=1)
            for age_hours, expect in ((25, "stale"),
                                      (7 * 24 + 1, "unavailable_bundled_fallback")):
                main.CACHE.clear()
                main.CACHE._store["holidays-csv"] = (
                    _time.monotonic() - age_hours * 3600,
                    "2026-12-10T00:00:00+08:00", days)
                hol = main.coverage()["holidays"]
                self.assertEqual(hol["official_csv_status"], expect)
                if expect == "stale":
                    self.assertIn(2028, hol["authoritative_years"])
                else:
                    self.assertNotIn(2028, hol["authoritative_years"])
        finally:
            (main.DEMO_MODE, main.HOLIDAY_CSV_URL,
             main.http_get_text) = saved
            main.CACHE.clear()


class TestCoverageFirstExampleBatchH(unittest.TestCase):
    def _client(self):
        import importlib.util
        path = os.path.join(os.path.dirname(__file__), "..", "examples",
                            "coverage_first_client.py")
        spec = importlib.util.spec_from_file_location("cfc", path)
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        return mod

    def _cov(self, **over):
        cov = {"demo_mode": False,
               "holidays": {"authoritative_years": [2026, 2027],
                            "official_csv_status": "ok"},
               "weather": {"data_status": "live_upstream_configured",
                           "last_refresh": "2026-12-11T09:00:00+08:00"},
               "fx": {"data_status": "live_upstream_configured",
                      "last_refresh": "2026-12-11T09:00:00+08:00"}}
        cov.update(over); return cov

    def test_missing_year_blocks_before_batch(self):
        ok, msgs = self._client().assess_coverage(self._cov(), [2026, 2028])
        self.assertFalse(ok); self.assertIn("2028", msgs[0])

    def test_unknown_freshness_is_note_not_fresh(self):
        cov = self._cov()
        cov["weather"]["last_refresh"] = None
        ok, msgs = self._client().assess_coverage(cov, [2026])
        self.assertTrue(ok)
        self.assertTrue(any("unknown" in m for m in msgs))

    def test_demo_and_not_configured_block_stale_csv_warns(self):
        c = self._client()
        self.assertFalse(c.assess_coverage(self._cov(demo_mode=True), [2026])[0])
        cov = self._cov(); cov["fx"]["data_status"] = "not_configured"
        self.assertFalse(c.assess_coverage(cov, [2026])[0])
        cov = self._cov(); cov["holidays"]["official_csv_status"] = "stale"
        ok, msgs = c.assess_coverage(cov, [2027])
        self.assertTrue(ok); self.assertTrue(any("stale" in m for m in msgs))


class TestSlowDripDeadlineAndLockWait(unittest.TestCase):
    """Astra P2 (2026-12-12): absolute upstream deadline + bounded
    cache-lock wait."""

    def test_read_bounded_aborts_slow_drip_at_deadline(self):
        import time as time_mod
        class Drip:
            def read1(self, n):
                time_mod.sleep(0.05)
                return b"x"  # never EOF, each chunk inside socket timeout
        t0 = time_mod.monotonic()
        with self.assertRaises(main.UpstreamError):
            main._read_bounded(Drip(), limit=10_000,
                               deadline=t0 + 0.22)
        self.assertLess(time_mod.monotonic() - t0, 1.0)

    def test_read_bounded_normal_and_too_large(self):
        import io
        self.assertEqual(main._read_bounded(io.BytesIO(b"abc")), b"abc")
        with self.assertRaises(main.UpstreamError):
            main._read_bounded(io.BytesIO(b"x" * 100), limit=10)

    def test_http_get_json_https_guard(self):
        with self.assertRaises(main.UpstreamError):
            main.http_get_json("http://example.com/x.json")

    def test_cache_lock_wait_bounded_timeout_and_stale(self):
        import threading
        import time as time_mod
        cache = main.Cache()
        cache.get_or_fetch("k", 0, lambda: "v1")  # stale candidate
        started, release = threading.Event(), threading.Event()
        def slow():
            started.set(); release.wait(5); return "v2"
        t = threading.Thread(
            target=lambda: cache.get_or_fetch("k", 0, slow), daemon=True)
        t.start(); self.assertTrue(started.wait(2))
        try:
            # Within stale bound: served stale instead of queueing.
            t0 = time_mod.monotonic()
            value, state, _ = cache.get_or_fetch(
                "k", 0, lambda: "never", max_stale_age_seconds=3600,
                lock_wait_seconds=0.2)
            self.assertEqual((value, state), ("v1", "stale"))
            self.assertLess(time_mod.monotonic() - t0, 1.0)
            # No usable stale: bounded TimeoutError, no failure recorded.
            with self.assertRaises(TimeoutError):
                cache.get_or_fetch(
                    "k", 0, lambda: "never", max_stale_age_seconds=0,
                    lock_wait_seconds=0.2)
            self.assertNotIn("k", cache._failures)
        finally:
            release.set(); t.join(2)
        self.assertEqual(
            cache.get_or_fetch("k", 60, lambda: "v3")[:2], ("v2", "hit"))


class TestRespSocketTimeoutShrink(unittest.TestCase):
    def test_socket_timeout_capped_to_remaining_budget(self):
        import time as time_mod
        seen = []
        class Sock:
            def settimeout(self, s): seen.append(s)
        class Raw:
            _sock = Sock()
        class Fp:
            raw = Raw()
        class Resp:
            fp = Fp()
            def read1(self, n): return b""
        main._read_bounded(Resp(), deadline=time_mod.monotonic() + 3)
        self.assertTrue(seen and 0 < seen[0] <= 3)


class TestConnectHeadersAbsoluteDeadline(unittest.TestCase):
    """P2 residual (2026-12-12): the absolute upstream deadline must
    cover DNS/connect/TLS/headers, not just the body. A drip of
    header lines (each inside the per-recv socket timeout) must be
    cut at the deadline; normal requests must be unaffected.

    The TLS dial is seamed to a plain socket to a local raw server
    (registered with the watchdog exactly as _connect_https does),
    so real http.client header parsing runs against drip bytes."""

    def setUp(self):
        import socket as socket_mod
        import threading
        self.requests = []
        self.handler = None  # fn(conn, path)
        self.server = socket_mod.socket()
        self.server.setsockopt(
            socket_mod.SOL_SOCKET, socket_mod.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(8)
        self.port = self.server.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        self._orig_connect = main._connect_https
        main._connect_https = self._plain_connect

    def tearDown(self):
        main._connect_https = self._orig_connect
        self._stop.set()
        self.server.close()

    def _plain_connect(self, host, port, timeout, deadline, watchdog):
        import socket as socket_mod
        sock = socket_mod.create_connection(("127.0.0.1", self.port),
                                            timeout=timeout)
        watchdog.register(sock)
        return sock

    def _serve(self):
        import threading
        while not self._stop.is_set():
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,),
                             daemon=True).start()

    def _handle(self, conn):
        try:
            conn.settimeout(5)
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                data += chunk
            self.requests.append(data)
            path = data.split(b" ")[1].decode()
            self.handler(conn, path)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _url(self, path):
        return f"https://127.0.0.1:{self.port}{path}"

    @staticmethod
    def _respond(conn, body=b"hello", status=b"200 OK", extra=b""):
        conn.sendall(b"HTTP/1.1 " + status + b"\r\n"
                     b"Content-Length: " + str(len(body)).encode()
                     + b"\r\n" + extra + b"\r\n" + body)

    def test_drip_headers_aborted_at_absolute_deadline(self):
        import time as time_mod

        def drip(conn, path):
            conn.sendall(b"HTTP/1.1 200 OK\r\n")
            end = time_mod.monotonic() + 1.2
            while time_mod.monotonic() < end:
                # Each line arrives well inside timeout=10, so only
                # the absolute deadline can stop this.
                conn.sendall(b"X-Drip: y\r\n")
                time_mod.sleep(0.08)
        self.handler = drip
        t0 = time_mod.monotonic()
        with self.assertRaises(main.UpstreamError) as ctx:
            main.http_get_text(self._url("/drip"), timeout=10,
                               deadline_seconds=0.5)
        elapsed = time_mod.monotonic() - t0
        self.assertIn("absolute deadline", str(ctx.exception))
        self.assertGreaterEqual(elapsed, 0.4)
        self.assertLess(elapsed, 2.0)

    def test_normal_request_unaffected(self):
        import time as time_mod
        self.handler = lambda conn, path: self._respond(conn, b"hello")
        t0 = time_mod.monotonic()
        out = main.http_get_text(self._url("/ok?x=1"), timeout=10,
                                 deadline_seconds=5)
        self.assertEqual(out, "hello")
        self.assertLess(time_mod.monotonic() - t0, 2.0)
        self.assertIn(b"GET /ok?x=1 ", self.requests[0])
        self.assertIn(b"User-Agent: taiwan-open-data-api/1.0",
                      self.requests[0])

    def test_slow_headers_within_deadline_complete(self):
        import time as time_mod

        def slow(conn, path):
            conn.sendall(b"HTTP/1.1 200 OK\r\n")
            for i in range(3):
                time_mod.sleep(0.08)
                conn.sendall(b"X-Slow: %d\r\n" % i)
            conn.sendall(b"Content-Length: 2\r\n\r\nok")
        self.handler = slow
        self.assertEqual(
            main.http_get_text(self._url("/slow"), timeout=10,
                               deadline_seconds=5), "ok")

    def test_redirect_followed_and_http_redirect_rejected(self):
        def handler(conn, path):
            if path == "/redir":
                self._respond(conn, b"", b"302 Found",
                              b"Location: /final\r\n")
            elif path == "/badredir":
                self._respond(conn, b"", b"302 Found",
                              b"Location: http://127.0.0.1/x\r\n")
            else:
                self._respond(conn, b"done")
        self.handler = handler
        self.assertEqual(
            main.http_get_text(self._url("/redir"), deadline_seconds=5),
            "done")
        with self.assertRaises(main.UpstreamError):
            main.http_get_text(self._url("/badredir"),
                               deadline_seconds=5)

    def test_http_error_status_is_upstream_error(self):
        self.handler = lambda conn, path: self._respond(
            conn, b"nope", b"500 Internal Server Error")
        with self.assertRaises(main.UpstreamError) as ctx:
            main.http_get_text(self._url("/err"), deadline_seconds=5)
        self.assertIn("HTTP 500", str(ctx.exception))

    def test_expired_deadline_never_dials(self):
        calls = []
        main._connect_https = lambda *a: calls.append(a)
        self.handler = lambda conn, path: self._respond(conn)
        with self.assertRaises(main.UpstreamError):
            main.http_get_text(self._url("/ok"), deadline_seconds=0)
        self.assertEqual(calls, [])

    def test_dns_resolution_bounded_by_deadline(self):
        import time as time_mod
        main._connect_https = self._orig_connect
        orig = main.socket.getaddrinfo

        def slow_dns(*args, **kwargs):
            time_mod.sleep(2)
            return orig(*args, **kwargs)
        main.socket.getaddrinfo = slow_dns
        try:
            t0 = time_mod.monotonic()
            with self.assertRaises(main.UpstreamError) as ctx:
                main.http_get_text("https://example.invalid/x",
                                   timeout=10, deadline_seconds=0.3)
            elapsed = time_mod.monotonic() - t0
        finally:
            main.socket.getaddrinfo = orig
        self.assertIn("absolute deadline", str(ctx.exception))
        self.assertLess(elapsed, 1.2)

    def test_watchdog_interrupts_blocked_recv_and_late_register(self):
        import socket as socket_mod
        import time as time_mod
        left, right = socket_mod.socketpair()
        try:
            watchdog = main._DeadlineWatchdog(
                time_mod.monotonic() + 0.2)
            watchdog.register(left)
            t0 = time_mod.monotonic()
            self.assertEqual(left.recv(1), b"")  # woken by shutdown
            self.assertLess(time_mod.monotonic() - t0, 1.5)
            self.assertTrue(watchdog.fired)
            # Registering after firing closes immediately.
            watchdog.register(right)
            self.assertEqual(right.fileno(), -1)
        finally:
            left.close()
            right.close()

    def test_watchdog_dup_cancel_and_fire_leave_original_open(self):
        # Sol P1: watchdog must shutdown via its own dup fd, never
        # close the caller's socket object (fd-reuse race).
        import socket as socket_mod
        import time as time_mod
        left, right = socket_mod.socketpair()
        try:
            watchdog = main._DeadlineWatchdog(
                time_mod.monotonic() + 60)
            watchdog.register(left)
            watchdog.cancel()
            right.sendall(b"x")
            self.assertEqual(left.recv(1), b"x")  # unaffected
            watchdog = main._DeadlineWatchdog(
                time_mod.monotonic() + 0.2)
            watchdog.register(left)
            self.assertEqual(left.recv(1), b"")  # woken by shutdown
            self.assertNotEqual(left.fileno(), -1)  # dup closed only
        finally:
            left.close()
            right.close()

    def test_dns_saturation_bounded_no_new_threads(self):
        import threading
        import time as time_mod
        main._connect_https = self._orig_connect
        acquired = 0
        try:
            while acquired < 4 and main._DNS_SLOTS.acquire(timeout=3):
                acquired += 1
            self.assertEqual(acquired, 4)
            before = threading.active_count()
            t0 = time_mod.monotonic()
            with self.assertRaises(main.UpstreamError) as ctx:
                main.http_get_text("https://example.invalid/x",
                                   timeout=10, deadline_seconds=0.3)
            self.assertIn("absolute deadline", str(ctx.exception))
            self.assertLess(time_mod.monotonic() - t0, 1.2)
            self.assertLessEqual(threading.active_count(), before + 1)
        finally:
            for _ in range(acquired):
                main._DNS_SLOTS.release()

    def test_tls_handshake_stall_cut_at_deadline(self):
        import time as time_mod
        # Real _connect_https against a plain server that never
        # speaks TLS: handshake recv must be cut by the watchdog.
        main._connect_https = self._orig_connect
        self.handler = lambda conn, path: time_mod.sleep(2)
        t0 = time_mod.monotonic()
        with self.assertRaises(main.UpstreamError) as ctx:
            main.http_get_text(self._url("/tls"), timeout=10,
                               deadline_seconds=0.5)
        self.assertIn("absolute deadline", str(ctx.exception))
        self.assertLess(time_mod.monotonic() - t0, 2.0)

    def test_truncated_body_rejected(self):
        def handler(conn, path):
            conn.sendall(b"HTTP/1.1 200 OK\r\n"
                         b"Content-Length: 10\r\n\r\nabc")
        self.handler = handler
        with self.assertRaises(main.UpstreamError):
            main.http_get_text(self._url("/trunc"), deadline_seconds=5)

    def test_malformed_redirect_and_empty_userinfo_rejected(self):
        self.handler = lambda conn, path: self._respond(
            conn, b"", b"302 Found",
            b"Location: https://[::1/bad\r\n")
        with self.assertRaises(main.UpstreamError):
            main.http_get_text(self._url("/badloc"), deadline_seconds=5)
        with self.assertRaises(main.UpstreamError):
            main.http_get_text("https://@127.0.0.1/x",
                               deadline_seconds=5)
