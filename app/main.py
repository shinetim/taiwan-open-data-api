"""Taiwan Open Data API (English) — zero-dependency Python service.

Wraps three Taiwan government open datasets (all OGDL-Taiwan-1.0,
commercial use + redistribution allowed with attribution):
  1. DGPA government work calendar (public holidays / make-up workdays)
  2. CWA 36-hour weather forecast by county/city (F-C0032-001)
  3. CBC daily NTD/USD interbank closing rate (current CBC table;
     legacy BP01D01en dataset discontinued 2012, rejected if stale)

Designed to sit behind the RapidAPI (Rapid/Nokia API Hub) gateway:
requests are verified with the X-RapidAPI-Proxy-Secret header when
RAPIDAPI_PROXY_SECRET is set. /health is always public for uptime checks.

Run:  python3 -m app.main            (PORT env, default 8080)
No third-party packages required.
"""
from __future__ import annotations

import csv
import hmac
import io
import json
import math
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# --------------------------------------------------------------------------
# Config (environment)
# --------------------------------------------------------------------------
PROXY_SECRET = os.environ.get("RAPIDAPI_PROXY_SECRET", "")
ALLOW_DIRECT = os.environ.get("ALLOW_DIRECT_ACCESS", "") == "1"  # local dev only
CWA_API_KEY = os.environ.get("CWA_API_KEY", "")          # free key, owner registers
HOLIDAY_CSV_URL = os.environ.get("HOLIDAY_CSV_URL", "")  # DGPA CSV for current year
DEMO_MODE = os.environ.get("DEMO_MODE", "") == "1"       # serve fixtures, flagged

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "..", "fixtures")


class ServiceUnavailable(Exception):
    """503: endpoint not configured / demo fixture missing.

    Distinct from 400 (bad input) and 502 (live upstream failed): the
    service itself cannot serve this endpoint right now, and must say so
    instead of silently serving stale demo data as if it were live.
    """


def load_fixture(name):
    try:
        with open(os.path.join(FIXTURES_DIR, name), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        raise ServiceUnavailable(
            f"demo fixture unavailable: {name} ({exc}); "
            "ship fixtures/ with the service or disable DEMO_MODE") from exc


ATTRIBUTION = {
    "holidays": "Source: Directorate-General of Personnel Administration (DGPA), "
                "Executive Yuan, Taiwan — data.gov.tw dataset 14718, "
                "Open Government Data License v1.0 (OGDL-Taiwan-1.0).",
    "weather": "Source: Central Weather Administration (CWA), MOTC, Taiwan — "
               "opendata.cwa.gov.tw dataset F-C0032-001, OGDL-Taiwan-1.0.",
    "fx": "Source: Central Bank of the Republic of China (Taiwan) (CBC) — "
          "NTD/USD interbank spot closing rate, OGDL-Taiwan-1.0.",
}

# --------------------------------------------------------------------------
# Small TTL cache with stale-on-error
# --------------------------------------------------------------------------
class Cache:
    def __init__(self):
        self._store = {}
        self._lock = threading.Lock()

    def get_or_fetch(self, key, ttl_seconds, fetcher):
        # Lock prevents a cold-start stampede: N concurrent first requests
        # used to fire N upstream fetches (CBC payload was 747KB / ~9s).
        with self._lock:
            now = time.time()
            hit = self._store.get(key)
            if hit and now - hit[0] < ttl_seconds:
                return hit[1], "hit"
            try:
                value = fetcher()
            except Exception:
                if hit:  # stale-on-error: better old data than a 502
                    return hit[1], "stale"
                raise
            self._store[key] = (now, value)
            return value, "miss"


CACHE = Cache()


def http_get_json(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": "taiwan-open-data-api/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_get_text(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": "taiwan-open-data-api/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    for enc in ("utf-8-sig", "big5"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------
# 1) Holidays — DGPA work calendar
# Bundled 2026-2027 named holidays (weekday holidays incl. observed /
# substitute days per the DGPA government office calendars; 2027 totals
# 121 days off = 104 weekend days + 17 weekday holidays, no make-up
# workdays). Refresh from the official CSV via HOLIDAY_CSV_URL yearly.
# Weekends are computed; make-up workdays come from the CSV. Years with
# no bundled/CSV data fall back to weekends-only and say so via
# data_status="weekends_only" instead of pretending to be complete.
# --------------------------------------------------------------------------
HOLIDAY_NAMES_EN = {
    "元旦": "New Year's Day", "春節": "Lunar New Year", "除夕": "Lunar New Year's Eve",
    "和平紀念日": "Peace Memorial Day", "兒童節": "Children's Day",
    "清明節": "Tomb Sweeping Day", "勞動節": "Labor Day",
    "端午節": "Dragon Boat Festival", "中秋節": "Mid-Autumn Festival",
    "教師節": "Teachers' Day", "國慶日": "National Day",
    "光復節": "Retrocession Day", "行憲紀念日": "Constitution Day",
    "補假": "Compensatory holiday", "補行上班": "Make-up workday",
}

# 2026 weekday public holidays (DGPA calendar; verify on refresh).
BUNDLED_HOLIDAYS = {
    2026: [
        ("2026-01-01", "New Year's Day"),
        ("2026-02-16", "Lunar New Year holiday"), ("2026-02-17", "Lunar New Year"),
        ("2026-02-18", "Lunar New Year holiday"), ("2026-02-19", "Lunar New Year holiday"),
        ("2026-02-20", "Lunar New Year holiday"),
        ("2026-02-27", "Peace Memorial Day (observed)"),
        ("2026-04-03", "Children's Day (observed)"),
        ("2026-04-06", "Tomb Sweeping Day (observed)"),
        ("2026-05-01", "Labor Day"),
        ("2026-06-19", "Dragon Boat Festival"),
        ("2026-09-25", "Mid-Autumn Festival"),
        ("2026-09-28", "Teachers' Day"),
        ("2026-10-09", "National Day (observed)"),
        ("2026-10-26", "Retrocession Day (observed)"),
        ("2026-12-25", "Constitution Day"),
    ],
    # 2027 weekday public holidays (DGPA 2027 / ROC 116 calendar,
    # approved 2026-05-21). Lunar New Year break 2027-02-04..02-10:
    # 02-06/02-07 fall on the weekend, so 02-09/02-10 are substitute
    # days. 2027-12-31 is the observed day for 2028-01-01 (Saturday).
    2027: [
        ("2027-01-01", "New Year's Day"),
        ("2027-02-04", "Day before Lunar New Year's Eve"),
        ("2027-02-05", "Lunar New Year's Eve"),
        ("2027-02-08", "Lunar New Year holiday"),
        ("2027-02-09", "Lunar New Year holiday (observed)"),
        ("2027-02-10", "Lunar New Year holiday (observed)"),
        ("2027-03-01", "Peace Memorial Day (observed)"),
        ("2027-04-05", "Tomb Sweeping Day"),
        ("2027-04-06", "Children's Day (observed)"),
        ("2027-04-30", "Labor Day (observed)"),
        ("2027-06-09", "Dragon Boat Festival"),
        ("2027-09-15", "Mid-Autumn Festival"),
        ("2027-09-28", "Teachers' Day"),
        ("2027-10-11", "National Day (observed)"),
        ("2027-10-25", "Retrocession Day"),
        ("2027-12-24", "Constitution Day (observed)"),
        ("2027-12-31", "New Year's Day 2028 (observed)"),
    ],
}


def parse_dgpa_csv(text):
    """Parse DGPA CSV: 西元日期,星期,是否放假,備註 (是否放假 2=holiday, 0=workday)."""
    days = {}
    for row in csv.DictReader(io.StringIO(text)):
        raw = (row.get("西元日期") or "").strip()
        if len(raw) != 8 or not raw.isdigit():
            continue
        iso = f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
        is_holiday = (row.get("是否放假") or "").strip() == "2"
        note = (row.get("備註") or "").strip()
        days[iso] = {
            "date": iso,
            "is_holiday": is_holiday,
            "is_makeup_workday": (not is_holiday) and "補行上班" in note,
            "name_en": HOLIDAY_NAMES_EN.get(note, note or None),
            "name_zh": note or None,
        }
    return days


def holiday_calendar(year):
    """Return {iso_date: day_dict} for a year, from CSV if configured."""
    if HOLIDAY_CSV_URL and not DEMO_MODE:
        def fetch():
            return parse_dgpa_csv(http_get_text(HOLIDAY_CSV_URL))
        days, _ = CACHE.get_or_fetch(f"holidays-csv", 24 * 3600, fetch)
        return {d: v for d, v in days.items() if d.startswith(str(year))}
    named = dict(BUNDLED_HOLIDAYS.get(year, []))
    days = {}
    d = date(year, 1, 1)
    while d.year == year:
        iso = d.isoformat()
        weekend = d.weekday() >= 5
        days[iso] = {
            "date": iso,
            "weekday": d.strftime("%A"),
            "is_holiday": weekend or iso in named,
            "is_weekend": weekend,
            "is_makeup_workday": False,
            "name_en": named.get(iso),
        }
        d += timedelta(days=1)
    return days


def holiday_data_status(year):
    if HOLIDAY_CSV_URL and not DEMO_MODE:
        return "official_csv"
    if year in BUNDLED_HOLIDAYS:
        return "bundled"
    return "weekends_only"  # no named-holiday data for this year yet


def holidays_for_year(year):
    cal = holiday_calendar(year)
    named = [v for v in cal.values() if v.get("name_en") and v["is_holiday"]]
    return {
        "year": year,
        "holidays": sorted(named, key=lambda x: x["date"]),
        "holiday_count_including_weekends": sum(1 for v in cal.values() if v["is_holiday"]),
        "makeup_workdays": sorted(
            [v for v in cal.values() if v.get("is_makeup_workday")],
            key=lambda x: x["date"]),
        "data_status": holiday_data_status(year),
    }


def holiday_check(iso):
    y, m, dd = map(int, iso.split("-"))
    cal = holiday_calendar(y)
    day = cal.get(iso)
    if day is None:
        raise ValueError(f"no calendar data for {iso}")
    return {"date": iso, "weekday": date(y, m, dd).strftime("%A"),
            "is_holiday": day["is_holiday"], "is_workday": not day["is_holiday"],
            "is_makeup_workday": day.get("is_makeup_workday", False),
            "name_en": day.get("name_en"),
            "data_status": holiday_data_status(y)}


def next_holiday(from_iso):
    y = int(from_iso[:4])
    for year in (y, y + 1):
        for h in holidays_for_year(year)["holidays"]:
            if h["date"] > from_iso:
                return {"from": from_iso, "next_holiday": h,
                        "data_status": holiday_data_status(year)}
    # Beyond bundled/CSV coverage (e.g. after the last bundled year):
    # explicit 503, not a 400 blaming the caller's input.
    raise ServiceUnavailable(
        f"no upcoming named holiday in calendar data after {from_iso}; "
        f"bundled years: {sorted(BUNDLED_HOLIDAYS)} — refresh calendar "
        "or set HOLIDAY_CSV_URL")


# --------------------------------------------------------------------------
# 2) Weather — CWA F-C0032-001 (36-hour forecast, 22 counties/cities)
# --------------------------------------------------------------------------
CITY_EN_TO_ZH = {
    "Taipei": "臺北市", "New Taipei": "新北市", "Taoyuan": "桃園市",
    "Taichung": "臺中市", "Tainan": "臺南市", "Kaohsiung": "高雄市",
    "Keelung": "基隆市", "Hsinchu City": "新竹市", "Hsinchu County": "新竹縣",
    "Miaoli": "苗栗縣", "Changhua": "彰化縣", "Nantou": "南投縣",
    "Yunlin": "雲林縣", "Chiayi City": "嘉義市", "Chiayi County": "嘉義縣",
    "Pingtung": "屏東縣", "Yilan": "宜蘭縣", "Hualien": "花蓮縣",
    "Taitung": "臺東縣", "Penghu": "澎湖縣", "Kinmen": "金門縣",
    "Lienchiang": "連江縣",
}
ELEMENT_EN = {"Wx": "weather", "PoP": "precipitation_probability_percent",
              "MinT": "min_temperature_c", "MaxT": "max_temperature_c",
              "CI": "comfort_index_zh"}


def parse_cwa_forecast(payload, city_en):
    locations = (payload.get("records", {}).get("location", []))
    zh = CITY_EN_TO_ZH[city_en]
    loc = next((l for l in locations if l.get("locationName") == zh), None)
    if loc is None:
        raise ValueError(f"city not in CWA response: {city_en}")
    periods = {}
    for el in loc.get("weatherElement", []):
        key = ELEMENT_EN.get(el.get("elementName"))
        if not key:
            continue
        for t in el.get("time", []):
            slot = periods.setdefault(t["startTime"], {"start": t["startTime"],
                                                        "end": t["endTime"]})
            raw = t.get("parameter", {}).get("parameterName")
            slot[key] = int(raw) if (raw is not None and re.fullmatch(r"-?\d+", str(raw))
                                     and key != "weather") else raw
    return {"city_en": city_en, "city_zh": zh,
            "forecast_periods": [periods[k] for k in sorted(periods)]}


def weather_forecast(city_en):
    city_en = next((c for c in CITY_EN_TO_ZH if c.lower() == city_en.strip().lower()), city_en)
    if city_en not in CITY_EN_TO_ZH:
        raise ValueError(f"unknown city; valid: {sorted(CITY_EN_TO_ZH)}")
    if DEMO_MODE:
        payload = load_fixture("cwa_forecast.json")  # 503 if not shipped
        out = parse_cwa_forecast(payload, city_en)
        out["data_status"] = "demo_fixture_not_live"
        return out
    if not CWA_API_KEY:
        # Never silently serve the stale demo fixture in production
        # (and it may not even be shipped): say 503, explicitly.
        raise ServiceUnavailable(
            "weather unavailable: CWA_API_KEY not configured on server")
    url = ("https://opendata.cwa.gov.tw/api/v1/rest/datastore/F-C0032-001"
           f"?Authorization={urllib.parse.quote(CWA_API_KEY)}&format=JSON")
    payload, _ = CACHE.get_or_fetch("cwa-f0032", 30 * 60,
                                    lambda: http_get_json(url))
    out = parse_cwa_forecast(payload, city_en)
    out["data_status"] = "live"
    return out


# --------------------------------------------------------------------------
# 3) FX — CBC daily NTD/USD closing rate (statistical DB item BP01D01en)
# --------------------------------------------------------------------------
def parse_cbc_rate(payload):
    """Latest (date, rate) from CBC payloads.

    Accepts the current CBC closing-rate HTML table (rows
    YYYY/MM/DD + rate) and the legacy API-JSON dataset shape.
    AUDIT 2026-12-11: the old BP01D01en API-JSON file is discontinued
    (meta.last_updated 2012-06-29, last row 2012-05-31 / 29.86) yet was
    served as "live" — now rejected by the staleness guard below.
    """
    pairs = []
    if isinstance(payload, str):
        pairs = [(f"{y}-{m}-{dd}", float(v)) for y, m, dd, v in
                 re.findall(r"(\d{4})/(\d{2})/(\d{2})</span></td>\s*"
                            r"<td[^>]*><span>([0-9.]+)</span>", payload)]
    else:
        def walk(node):
            if isinstance(node, list):
                if (len(node) >= 2 and isinstance(node[0], str)
                        and re.fullmatch(r"\d{8}", node[0])):
                    try:
                        pairs.append((f"{node[0][:4]}-{node[0][4:6]}-{node[0][6:]}",
                                      float(node[1])))
                    except (TypeError, ValueError):
                        pass
                for item in node:
                    walk(item)
            elif isinstance(node, dict):
                for item in node.values():
                    walk(item)
        walk(payload)
    pairs = [(d, v) for d, v in pairs if 10 < v < 100]
    if not pairs:
        raise ValueError("no rate rows in CBC payload")
    pairs.sort()
    latest_date, rate = pairs[-1]
    age = (date.today() - date.fromisoformat(latest_date)).days
    if age > 14:  # discontinued/stale upstream must not pose as live
        raise ValueError(f"CBC rate stale: latest {latest_date} ({age}d old)")
    return {"date": latest_date, "pair": "USD/TWD", "rate": rate,
            "meaning": "TWD per 1 USD, interbank spot closing rate"}


CBC_RATE_URL = "https://www.cbc.gov.tw/en/lp-700-2-1-20.html"


def fx_usd_twd():
    if DEMO_MODE:
        payload = load_fixture("cbc_rate.json")  # 503 if not shipped
        # Fixture dates are illustrative; bypass staleness via direct parse
        # of its rows without the live guard by temporarily trusting shape.
        rows = payload.get("dataset", [])
        if not rows:
            raise ValueError("empty fx fixture")
        d, v = sorted(rows)[-1]
        out = {"date": f"{str(d)[:4]}-{str(d)[4:6]}-{str(d)[6:]}",
               "pair": "USD/TWD", "rate": float(v),
               "meaning": "TWD per 1 USD, interbank spot closing rate"}
        out["data_status"] = "demo_fixture_not_live"
        return out
    payload, _ = CACHE.get_or_fetch("cbc-closing-rate", 3600,
                                    lambda: http_get_text(CBC_RATE_URL))
    out = parse_cbc_rate(payload)
    out["data_status"] = "live"
    return out


def fx_convert(amount, from_cur, to_cur):
    if not math.isfinite(amount) or amount < 0:
        raise ValueError("amount must be a finite number >= 0")
    rate = fx_usd_twd()["rate"]
    if (from_cur, to_cur) == ("USD", "TWD"):
        result = amount * rate
    elif (from_cur, to_cur) == ("TWD", "USD"):
        result = amount / rate
    else:
        raise ValueError("only USD<->TWD supported")
    return {"amount": amount, "from": from_cur, "to": to_cur,
            "rate_usd_twd": rate, "result": round(result, 4)}


# --------------------------------------------------------------------------
# HTTP layer
# --------------------------------------------------------------------------
def authorized(headers):
    if ALLOW_DIRECT or not PROXY_SECRET:
        return True
    sent = headers.get("X-RapidAPI-Proxy-Secret", "")
    return hmac.compare_digest(sent, PROXY_SECRET)


ROUTES = {}


def route(path):
    def deco(fn):
        ROUTES[path] = fn
        return fn
    return deco


@route("/health")
def health(q):
    return 200, {"status": "ok", "service": "taiwan-open-data-api",
                 "version": "1.0.0", "demo_mode": DEMO_MODE,
                 "gateway_auth_configured": bool(PROXY_SECRET)}


@route("/v1/holidays")
def holidays(q):
    year = int(q.get("year", [date.today().year])[0])
    if not 2000 <= year <= 2100:
        raise ValueError("year must be between 2000 and 2100")
    return 200, {**holidays_for_year(year), "attribution": ATTRIBUTION["holidays"]}


@route("/v1/holidays/check")
def holidays_check(q):
    if "date" not in q:
        raise ValueError("missing required query parameter: date (YYYY-MM-DD)")
    iso = q["date"][0]
    date.fromisoformat(iso)  # raises ValueError with clear message if invalid
    return 200, {**holiday_check(iso), "attribution": ATTRIBUTION["holidays"]}


@route("/v1/holidays/next")
def holidays_next(q):
    from_iso = q.get("from", [date.today().isoformat()])[0]
    return 200, {**next_holiday(from_iso), "attribution": ATTRIBUTION["holidays"]}


@route("/v1/weather/forecast")
def weather(q):
    city = q.get("city", ["Taipei"])[0]
    return 200, {**weather_forecast(city), "attribution": ATTRIBUTION["weather"]}


@route("/v1/weather/cities")
def cities(q):
    return 200, {"cities": sorted(CITY_EN_TO_ZH)}


@route("/v1/fx/usd-twd")
def fx(q):
    return 200, {**fx_usd_twd(), "attribution": ATTRIBUTION["fx"]}


@route("/v1/fx/convert")
def convert(q):
    if "amount" not in q:
        raise ValueError("missing required query parameter: amount")
    amount = float(q["amount"][0])
    return 200, {**fx_convert(amount, q.get("from", ["USD"])[0].upper(),
                              q.get("to", ["TWD"])[0].upper()),
                 "attribution": ATTRIBUTION["fx"]}


class Handler(BaseHTTPRequestHandler):
    def do_HEAD(self):  # uptime pingers / Render health checks
        if urllib.parse.urlparse(self.path).path.rstrip("/") in ("", "/health"):
            data = b""
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.send_response(404); self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path, query = parsed.path.rstrip("/") or "/", urllib.parse.parse_qs(parsed.query)
        if path != "/health" and not authorized(self.headers):
            return self._send(403, {"error": "direct access forbidden; "
                                            "use the RapidAPI gateway"})
        fn = ROUTES.get(path)
        if fn is None:
            return self._send(404, {"error": "not found",
                                    "endpoints": sorted(ROUTES)})
        try:
            status, body = fn(query)
        except ServiceUnavailable as exc:
            return self._send(503, {"error": str(exc),
                                    "data_status": "unavailable"})
        except (KeyError, ValueError) as exc:
            return self._send(400, {"error": str(exc)})
        except Exception as exc:  # upstream failure with no stale cache
            return self._send(502, {"error": f"upstream unavailable: {exc}"})
        self._send(status, body)

    def _send(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "public, max-age=300" if status == 200 else "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # keep logs clean; host platform logs requests
        pass


def main():
    port = int(os.environ.get("PORT", "8080"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
