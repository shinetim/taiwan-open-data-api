"""Batch AT: caching guide claims locked to code + SDK behaviour."""
import pathlib, sys, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "examples" / "sdk"))
GUIDE = (ROOT / "docs/caching.md").read_text()
QUICK = (ROOT / "docs/quickstart.md").read_text()
LISTING = (ROOT / "listing-copy.md").read_text()
EXREADME = (ROOT / "examples/README.md").read_text()
SRC = (ROOT / "app/main.py").read_text()
PY = (ROOT / "examples/sdk/taiwan_open_data.py").read_text()
JS = (ROOT / "examples/sdk/taiwan-open-data.mjs").read_text()

class CachingGuide(unittest.TestCase):
    def test_headers_match_code(self):
        self.assertIn('"private, max-age=300"', SRC)
        self.assertIn('"no-store"', SRC); self.assertIn('"public, max-age=60"', SRC)
        for t in ("private,\n  max-age=300", "no-store", "public, max-age=60",
                  "No ETag", "webhooks"):
            self.assertIn(t, GUIDE)
        self.assertNotIn("ETag", SRC)  # guide's no-ETag claim stays true

    def test_ttls_match_sdk(self):
        import taiwan_open_data as sdk
        self.assertEqual(sdk._TTL["/v1/weather/forecast"], 1800)
        self.assertEqual(sdk._TTL["/v1/fx/usd-twd"], 3600)
        self.assertEqual(sdk._TTL["/v1/coverage"], 86400)
        for t in ("30 min", "1 h", "24 h", "60 s"):
            self.assertIn(t, GUIDE)
        self.assertIn("stale", PY); self.assertIn("demo_fixture_not_live", PY)
        self.assertIn("60_000", JS); self.assertIn("demo_fixture_not_live", JS)

    def test_stale_and_demo_not_held_full_ttl(self):
        import io, json, taiwan_open_data as sdk
        calls = []
        class Resp:
            headers = {}
            def __init__(self, body): self._b = json.dumps(body).encode()
            def read(self): return self._b
            def __enter__(self): return self
            def __exit__(self, *a): return False
        bodies = [{"data_status": "stale"}, {"data_status": "stale"},
                  {"data_status": "demo_fixture_not_live"},
                  {"data_status": "demo_fixture_not_live"},
                  {"data_status": "live"}]
        def opener(req, timeout=None):
            calls.append(req.full_url); return Resp(bodies[len(calls)-1])
        now = [1000.0]
        api = sdk.TaiwanOpenData(api_key="test", opener=opener,
                                 clock=lambda: now[0])
        api.weather_forecast("Taipei"); api.weather_forecast("Taipei")
        self.assertEqual(len(calls), 1)      # within 60s backoff
        now[0] += 61
        api.weather_forecast("Taipei")
        self.assertEqual(len(calls), 2)      # stale not held 30 min
        api.fx_usd_twd(); api.fx_usd_twd()
        self.assertEqual(len(calls), 4)      # demo never cached

    def test_linked(self):
        for text in (QUICK, LISTING, EXREADME):
            self.assertIn("caching", text.lower())

if __name__ == "__main__":
    unittest.main()

class SolRegressions(unittest.TestCase):
    def test_taipei_midnight_cap(self):
        import datetime, taiwan_open_data as sdk
        tz = datetime.timezone(datetime.timedelta(hours=8))
        late = datetime.datetime(2026, 12, 31, 23, 59, tzinfo=tz)
        self.assertEqual(sdk._until_taipei_midnight(late), 60)
        noon = datetime.datetime(2026, 12, 31, 12, 0, tzinfo=tz)
        self.assertEqual(sdk._until_taipei_midnight(noon), 12 * 3600)

    def test_stale_absolute_bound(self):
        import datetime, taiwan_open_data as sdk
        now = datetime.datetime(2026, 12, 11, 12, 0,
                                tzinfo=datetime.timezone.utc)
        body = {"data_status": "stale",
                "fetched_at": "2026-12-11T06:00:30+00:00"}  # 5h59m30 old
        self.assertEqual(sdk._cache_life("/v1/weather/forecast", None,
                                         body, now=now), 30)
        body["fetched_at"] = "2026-12-11T05:00:00+00:00"  # past 6h
        self.assertEqual(sdk._cache_life("/v1/weather/forecast", None,
                                         body, now=now), 0)
