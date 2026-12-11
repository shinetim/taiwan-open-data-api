"""Taiwan Open Data API (English) — zero-dependency Python service.

Wraps three Taiwan government open datasets (all OGDL-Taiwan-1.0,
commercial use + redistribution allowed with attribution):
  1. DGPA government work calendar (public holidays / make-up workdays)
  2. CWA 36-hour weather forecast by county/city (F-C0032-001)
  3. CBC daily NTD/USD interbank closing rate (current CBC table;
     legacy BP01D01en dataset discontinued 2012, rejected if stale)

Designed to sit behind the RapidAPI (Rapid/Nokia API Hub) gateway:
requests are verified with the X-RapidAPI-Proxy-Secret header.
Auth is fail-closed: without RAPIDAPI_PROXY_SECRET every protected
endpoint returns 403, and main() refuses to start in production mode
(no DEMO_MODE) when the secret is blank or ALLOW_DIRECT_ACCESS=1.
ALLOW_DIRECT_ACCESS is honoured only together with DEMO_MODE (local
development). /health is always public for uptime checks.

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
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

TAIPEI_TZ = ZoneInfo("Asia/Taipei")


def taipei_now():
    return datetime.now(TAIPEI_TZ)


def taipei_today():
    """Business date in Taiwan, regardless of host timezone (UTC hosts
    would otherwise use yesterday for the first 8 hours of a Taipei day)."""
    return taipei_now().date()

# --------------------------------------------------------------------------
# Config (environment)
# --------------------------------------------------------------------------
PROXY_SECRET = os.environ.get("RAPIDAPI_PROXY_SECRET", "")
ALLOW_DIRECT = os.environ.get("ALLOW_DIRECT_ACCESS", "") == "1"  # local dev only
CWA_API_KEY = os.environ.get("CWA_API_KEY", "")          # free key, owner registers
HOLIDAY_CSV_URL = os.environ.get("HOLIDAY_CSV_URL", "")  # DGPA CSV for current year
DEMO_MODE = os.environ.get("DEMO_MODE", "") == "1"       # serve fixtures, flagged


def _env_number(name, default, cast):
    try:
        value = cast(os.environ.get(name, ""))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


MAX_CONNECTIONS = _env_number("MAX_CONNECTIONS", 64, int)
SOCKET_TIMEOUT_SECONDS = _env_number("SOCKET_TIMEOUT_SECONDS", 15.0, float)


def validate_config(demo_mode=None, allow_direct=None, proxy_secret=None):
    """Refuse to start a production instance that would serve paid
    endpoints unauthenticated. Local dev = DEMO_MODE=1 (+ optionally
    ALLOW_DIRECT_ACCESS=1); anything else needs a real proxy secret."""
    demo_mode = DEMO_MODE if demo_mode is None else demo_mode
    allow_direct = ALLOW_DIRECT if allow_direct is None else allow_direct
    proxy_secret = PROXY_SECRET if proxy_secret is None else proxy_secret
    if demo_mode:
        return
    if allow_direct:
        raise RuntimeError(
            "refusing to start: ALLOW_DIRECT_ACCESS=1 outside DEMO_MODE "
            "would bypass gateway auth")
    if not (proxy_secret or "").strip():
        raise RuntimeError(
            "refusing to start: RAPIDAPI_PROXY_SECRET is blank outside "
            "DEMO_MODE (auth is fail-closed)")

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "..", "fixtures")


class UpstreamError(ValueError):
    """502: upstream returned unusable data (bad schema, stale rows,
    error page with HTTP 200). Subclasses ValueError for callers that
    already treat parse failures that way; the HTTP layer maps it to
    502 before the generic ValueError -> 400 branch, so upstream faults
    are never blamed on the caller's input. Raised *inside* cache
    fetchers, i.e. before anything is written to the cache."""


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
# Small TTL cache: per-key single-flight, bounded stale-on-error,
# failure backoff. Fetchers must validate upstream data and raise
# before returning, so only validated values ever enter the cache.
# --------------------------------------------------------------------------
class Cache:
    def __init__(self, clock=time.monotonic):
        self._store = {}     # key -> (fetched_monotonic, fetched_at_iso, value)
        self._locks = {}     # key -> Lock (single-flight per key)
        self._failures = {}  # key -> (failed_monotonic, exception)
        self._guard = threading.Lock()  # protects the dicts only, never I/O
        self._clock = clock

    def _key_lock(self, key):
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())

    def clear(self):
        with self._guard:
            self._store.clear()
            self._failures.clear()

    def get_or_fetch(self, key, ttl_seconds, fetcher,
                     max_stale_age_seconds=None, failure_backoff_seconds=30):
        """Return (value, state, fetched_at_iso); state is hit|miss|stale.

        Only requests for the same key wait on each other; a slow CBC
        fetch no longer blocks weather/CSV. Stale data is served on
        refresh failure only while its total age is within
        max_stale_age_seconds (default: ttl, i.e. effectively no stale).
        After a failed refresh, further refreshes are suppressed for
        failure_backoff_seconds so a queued batch shares one upstream
        attempt instead of each waiting through its own timeout."""
        if max_stale_age_seconds is None:
            max_stale_age_seconds = ttl_seconds
        with self._key_lock(key):
            now = self._clock()
            hit = self._store.get(key)
            if hit and now - hit[0] < ttl_seconds:
                return hit[2], "hit", hit[1]
            failure = self._failures.get(key)
            if failure and now - failure[0] < failure_backoff_seconds:
                if hit and now - hit[0] <= max_stale_age_seconds:
                    return hit[2], "stale", hit[1]
                raise failure[1]
            try:
                value = fetcher()
            except Exception as exc:
                self._failures[key] = (self._clock(), exc)
                if hit and self._clock() - hit[0] <= max_stale_age_seconds:
                    return hit[2], "stale", hit[1]
                raise
            fetched_at = taipei_now().isoformat(timespec="seconds")
            self._store[key] = (self._clock(), fetched_at, value)
            self._failures.pop(key, None)
            return value, "miss", fetched_at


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
# Bundled 2026-2027 named holidays per the DGPA government office
# calendars, including named holidays that fall on a weekend (e.g.
# National Day 2026-10-10, a Saturday) alongside their observed /
# substitute weekday, so /check names them and /next finds them.
# 2027 totals 121 days off = 104 weekend days + 17 weekday holidays,
# no make-up workdays (weekend named days add names, not days off).
# Refresh from the official CSV via HOLIDAY_CSV_URL yearly; the CSV is
# applied per year only when it completely covers that year, otherwise
# that year's bundled data is used. Years with no bundled/CSV data are
# weekends-only and explicitly incomplete: weekday workday status is
# reported as unknown (null), never assumed.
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
        ("2026-02-28", "Peace Memorial Day"),
        ("2026-04-03", "Children's Day (observed)"),
        ("2026-04-04", "Children's Day"),
        ("2026-04-05", "Tomb Sweeping Day"),
        ("2026-04-06", "Tomb Sweeping Day (observed)"),
        ("2026-05-01", "Labor Day"),
        ("2026-06-19", "Dragon Boat Festival"),
        ("2026-09-25", "Mid-Autumn Festival"),
        ("2026-09-28", "Teachers' Day"),
        ("2026-10-09", "National Day (observed)"),
        ("2026-10-10", "National Day"),
        ("2026-10-25", "Retrocession Day"),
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
        ("2027-02-06", "Lunar New Year"),
        ("2027-02-07", "Lunar New Year holiday"),
        ("2027-02-08", "Lunar New Year holiday"),
        ("2027-02-09", "Lunar New Year holiday (observed)"),
        ("2027-02-10", "Lunar New Year holiday (observed)"),
        ("2027-02-28", "Peace Memorial Day"),
        ("2027-03-01", "Peace Memorial Day (observed)"),
        ("2027-04-04", "Children's Day"),
        ("2027-04-05", "Tomb Sweeping Day"),
        ("2027-04-06", "Children's Day (observed)"),
        ("2027-04-30", "Labor Day (observed)"),
        ("2027-05-01", "Labor Day"),
        ("2027-06-09", "Dragon Boat Festival"),
        ("2027-09-15", "Mid-Autumn Festival"),
        ("2027-09-28", "Teachers' Day"),
        ("2027-10-10", "National Day"),
        ("2027-10-11", "National Day (observed)"),
        ("2027-10-25", "Retrocession Day"),
        ("2027-12-24", "Constitution Day (observed)"),
        ("2027-12-25", "Constitution Day"),
        ("2027-12-31", "New Year's Day 2028 (observed)"),
    ],
}


def parse_iso_date(value, field="date"):
    """Strict YYYY-MM-DD within a sane year range; shared by every
    date endpoint so 2026-02-30 and 2026-2-3 are both 400s."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(f"{field} must be YYYY-MM-DD, got {value!r}")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} is not a real calendar date: {value}") from None
    if not 2000 <= parsed.year <= 2100:
        raise ValueError(f"{field} year must be between 2000 and 2100")
    return parsed


def parse_dgpa_csv(text):
    """Parse + validate DGPA CSV: 西元日期,星期,是否放假,備註
    (是否放假 2=holiday, 0=workday). Raises UpstreamError on malformed
    rows so a bad payload is rejected before it can enter the cache."""
    reader = csv.DictReader(io.StringIO(text))
    fields = reader.fieldnames or []
    if "西元日期" not in fields or "是否放假" not in fields:
        raise UpstreamError(
            f"DGPA CSV missing required columns (got {fields}); "
            "upstream may have returned an error page")
    days = {}
    for row in reader:
        raw = (row.get("西元日期") or "").strip()
        flag = (row.get("是否放假") or "").strip()
        if not raw and not flag:
            continue  # tolerate blank lines
        if len(raw) != 8 or not raw.isdigit() or flag not in ("0", "2"):
            raise UpstreamError(f"malformed DGPA CSV row: {row!r}")
        try:
            parsed = date(int(raw[:4]), int(raw[4:6]), int(raw[6:]))
        except ValueError:
            raise UpstreamError(f"invalid date in DGPA CSV: {raw}") from None
        iso = parsed.isoformat()
        if iso in days:
            raise UpstreamError(f"duplicate date in DGPA CSV: {iso}")
        is_holiday = flag == "2"
        note = (row.get("備註") or "").strip()
        days[iso] = {
            "date": iso,
            "weekday": parsed.strftime("%A"),
            "is_holiday": is_holiday,
            "is_weekend": parsed.weekday() >= 5,
            "is_makeup_workday": (not is_holiday) and "補行上班" in note,
            "name_en": HOLIDAY_NAMES_EN.get(note, note or None),
            "name_zh": note or None,
        }
    if not days:
        raise UpstreamError("DGPA CSV contained no day rows")
    return days


def _csv_covers_year(days, year):
    """True only if every date of the year is present; a single-year
    CSV must not shadow bundled data for other years."""
    d = date(year, 1, 1)
    while d.year == year:
        if d.isoformat() not in days:
            return False
        d += timedelta(days=1)
    return True


def _fetch_holiday_csv():
    days = parse_dgpa_csv(http_get_text(HOLIDAY_CSV_URL))
    years = {int(d[:4]) for d in days}
    if not any(_csv_covers_year(days, y) for y in years):
        raise UpstreamError(
            "DGPA CSV does not completely cover any year; refusing to cache")
    return days


def _computed_calendar(year):
    """Weekends + bundled named holidays (weekends-only if unbundled)."""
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


def _calendar_with_status(year):
    """(calendar, data_status, complete) choosing the source per year:
    complete official CSV > bundled > weekends-only (incomplete).
    If the CSV is configured but unreachable and the year is bundled,
    serve bundled (labelled as such); with no fallback, propagate the
    upstream error instead of asserting weekends-only as fact."""
    if HOLIDAY_CSV_URL and not DEMO_MODE:
        try:
            days, _state, _fetched = CACHE.get_or_fetch(
                "holidays-csv", 24 * 3600, _fetch_holiday_csv,
                max_stale_age_seconds=7 * 24 * 3600)
        except Exception:
            if year not in BUNDLED_HOLIDAYS:
                raise
        else:
            if _csv_covers_year(days, year):
                cal = {d: v for d, v in days.items()
                       if d.startswith(f"{year}-")}
                return cal, "official_csv", True
            # CSV covers some other year: fall through to bundled /
            # weekends-only for this year instead of returning empty
            # data labelled official_csv.
    if year in BUNDLED_HOLIDAYS:
        return _computed_calendar(year), "bundled", True
    return _computed_calendar(year), "weekends_only", False


def holiday_calendar(year):
    """Return {iso_date: day_dict} for a year (see _calendar_with_status)."""
    return _calendar_with_status(year)[0]


def holiday_data_status(year):
    return _calendar_with_status(year)[1]


def holidays_for_year(year):
    cal, status, complete = _calendar_with_status(year)
    named = [v for v in cal.values() if v.get("name_en") and v["is_holiday"]]
    return {
        "year": year,
        "holidays": sorted(named, key=lambda x: x["date"]),
        # Date-set count: weekend named holidays are not double-counted.
        "holiday_count_including_weekends": sum(
            1 for v in cal.values() if v["is_holiday"]),
        "makeup_workdays": sorted(
            [v for v in cal.values() if v.get("is_makeup_workday")],
            key=lambda x: x["date"]),
        "data_status": status,
        "data_complete": complete,
    }


def holiday_check(iso):
    parsed = parse_iso_date(iso)
    cal, status, complete = _calendar_with_status(parsed.year)
    day = cal.get(iso)
    if day is None:
        raise ServiceUnavailable(f"no calendar data for {iso}")
    if complete or day["is_holiday"]:
        # Complete data, or a weekend (certain even without holiday data).
        is_holiday, is_workday = day["is_holiday"], not day["is_holiday"]
    else:
        # Weekday in a year with no holiday data: unknown, not "workday".
        is_holiday = is_workday = None
    return {"date": iso, "weekday": parsed.strftime("%A"),
            "is_holiday": is_holiday, "is_workday": is_workday,
            "is_makeup_workday": day.get("is_makeup_workday", False),
            "name_en": day.get("name_en"),
            "data_status": status, "data_complete": complete}


def next_holiday(from_iso):
    parsed = parse_iso_date(from_iso, field="from")
    for year in (parsed.year, parsed.year + 1):
        result = holidays_for_year(year)
        for h in result["holidays"]:
            if h["date"] > from_iso:
                return {"from": from_iso, "next_holiday": h,
                        "data_status": result["data_status"],
                        "data_complete": result["data_complete"]}
        if not result["data_complete"]:
            break  # cannot know the next named holiday in unknown years
    # Beyond bundled/CSV coverage: explicit 503, not a 400 blaming input.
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


def _parse_cwa_time(value):
    """CWA timestamps are naive Asia/Taipei local time."""
    try:
        return datetime.fromisoformat(str(value)).replace(tzinfo=TAIPEI_TZ)
    except ValueError:
        raise UpstreamError(f"unparseable CWA timestamp: {value!r}") from None


def validate_cwa_payload(payload, now=None):
    """Schema + freshness validation, run inside the cache fetcher so
    an HTTP-200 error page / truncated payload never enters the cache.
    Requires every known city, the core elements, parseable periods,
    and at least one period that has not already ended."""
    now = now or taipei_now()
    if not isinstance(payload, dict):
        raise UpstreamError("CWA payload is not a JSON object")
    if str(payload.get("success", "")).lower() not in ("true", "1"):
        raise UpstreamError(
            f"CWA payload success={payload.get('success')!r}, not true")
    locations = (payload.get("records") or {}).get("location")
    if not isinstance(locations, list) or not locations:
        raise UpstreamError("CWA payload has no records.location list")
    by_name = {loc.get("locationName"): loc for loc in locations
               if isinstance(loc, dict)}
    missing = [zh for zh in CITY_EN_TO_ZH.values() if zh not in by_name]
    if missing:
        raise UpstreamError(f"CWA payload missing cities: {missing}")
    latest_end = None
    for zh, loc in by_name.items():
        elements = loc.get("weatherElement")
        if not isinstance(elements, list) or not elements:
            raise UpstreamError(f"CWA location {zh} has no weatherElement")
        seen = set()
        for el in elements:
            if not isinstance(el, dict):
                raise UpstreamError(f"CWA location {zh} has malformed element")
            name = el.get("elementName")
            if name not in ELEMENT_EN:
                continue
            seen.add(name)
            times = el.get("time")
            if not isinstance(times, list) or not times:
                raise UpstreamError(f"CWA {zh}/{name} has no time periods")
            for t in times:
                if not isinstance(t, dict) or "startTime" not in t \
                        or "endTime" not in t:
                    raise UpstreamError(f"CWA {zh}/{name} period malformed")
                start = _parse_cwa_time(t["startTime"])
                end = _parse_cwa_time(t["endTime"])
                if end <= start:
                    raise UpstreamError(f"CWA {zh}/{name} period end <= start")
                if not isinstance(t.get("parameter"), dict) \
                        or t["parameter"].get("parameterName") is None:
                    raise UpstreamError(f"CWA {zh}/{name} missing parameterName")
                latest_end = end if latest_end is None else max(latest_end, end)
        if not {"Wx", "PoP", "MinT", "MaxT"} <= seen:
            raise UpstreamError(f"CWA location {zh} missing core elements")
    if latest_end is None or latest_end <= now:
        raise UpstreamError(
            f"CWA forecast periods all ended by {latest_end}; refusing "
            "to cache/serve expired forecast as live")
    return payload


def parse_cwa_forecast(payload, city_en):
    locations = ((payload or {}).get("records") or {}).get("location") or []
    zh = CITY_EN_TO_ZH[city_en]
    loc = next((l for l in locations
                if isinstance(l, dict) and l.get("locationName") == zh), None)
    if loc is None:
        raise UpstreamError(f"city not in CWA response: {city_en}")
    periods = {}
    for el in loc.get("weatherElement") or []:
        if not isinstance(el, dict):
            continue
        key = ELEMENT_EN.get(el.get("elementName"))
        if not key:
            continue
        for t in el.get("time") or []:
            if not isinstance(t, dict) or "startTime" not in t:
                raise UpstreamError("malformed CWA time period")
            slot = periods.setdefault(t["startTime"], {"start": t["startTime"],
                                                        "end": t.get("endTime")})
            raw = (t.get("parameter") or {}).get("parameterName")
            slot[key] = int(raw) if (raw is not None and re.fullmatch(r"-?\d+", str(raw))
                                     and key != "weather") else raw
    if not periods:
        raise UpstreamError(f"no forecast periods for {city_en} in CWA response")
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
        out["fetched_at"] = None
        return out
    if not CWA_API_KEY:
        # Never silently serve the stale demo fixture in production
        # (and it may not even be shipped): say 503, explicitly.
        raise ServiceUnavailable(
            "weather unavailable: CWA_API_KEY not configured on server")
    url = ("https://opendata.cwa.gov.tw/api/v1/rest/datastore/F-C0032-001"
           f"?Authorization={urllib.parse.quote(CWA_API_KEY)}&format=JSON")
    # Validate inside the fetcher: only good payloads are cached.
    payload, state, fetched_at = CACHE.get_or_fetch(
        "cwa-f0032", 30 * 60,
        lambda: validate_cwa_payload(http_get_json(url)),
        max_stale_age_seconds=6 * 3600)
    out = parse_cwa_forecast(payload, city_en)
    now = taipei_now()
    current = [p for p in out["forecast_periods"]
               if _parse_cwa_time(p["end"]) > now]
    if not current:
        raise ServiceUnavailable(
            "weather forecast periods have all ended; upstream refresh "
            "is failing and cached data is no longer usable")
    out["forecast_periods"] = current
    out["data_status"] = "stale" if state == "stale" else "live"
    out["cache_status"] = state
    out["fetched_at"] = fetched_at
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
    valid = []
    for d, v in pairs:
        if not (math.isfinite(v) and 10 < v < 100):
            continue
        try:
            parsed = date.fromisoformat(d)
        except ValueError:
            continue  # e.g. 2026-02-30 in a malformed upstream table
        valid.append((parsed, v))
    if not valid:
        raise UpstreamError("no valid rate rows in CBC payload")
    valid.sort()
    latest, rate = valid[-1]
    age = (taipei_today() - latest).days
    if age > 14:  # discontinued/stale upstream must not pose as live
        raise UpstreamError(
            f"CBC rate stale: latest {latest.isoformat()} ({age}d old)")
    if age < -1:
        raise UpstreamError(
            f"CBC rate date in the future: {latest.isoformat()}")
    return {"date": latest.isoformat(), "pair": "USD/TWD", "rate": rate,
            "meaning": "TWD per 1 USD, interbank spot closing rate"}


CBC_RATE_URL = "https://www.cbc.gov.tw/en/lp-700-2-1-20.html"


def fx_usd_twd():
    if DEMO_MODE:
        payload = load_fixture("cbc_rate.json")  # 503 if not shipped
        # Fixture dates are illustrative; bypass staleness via direct parse
        # of its rows without the live guard by temporarily trusting shape.
        rows = payload.get("dataset", [])
        if not rows:
            raise ServiceUnavailable("empty fx fixture")
        d, v = sorted(rows)[-1]
        out = {"date": f"{str(d)[:4]}-{str(d)[4:6]}-{str(d)[6:]}",
               "pair": "USD/TWD", "rate": float(v),
               "meaning": "TWD per 1 USD, interbank spot closing rate"}
        out["data_status"] = "demo_fixture_not_live"
        out["fetched_at"] = None
        return out
    # Parse/validate inside the fetcher: an error page or stale table
    # raises before caching and never displaces the last good rate.
    cached, state, fetched_at = CACHE.get_or_fetch(
        "cbc-closing-rate", 3600,
        lambda: parse_cbc_rate(http_get_text(CBC_RATE_URL)),
        max_stale_age_seconds=3 * 24 * 3600)
    out = dict(cached)
    if (taipei_today() - date.fromisoformat(out["date"])).days > 14:
        raise ServiceUnavailable(
            f"CBC rate too old to serve: latest {out['date']}")
    out["data_status"] = "stale" if state == "stale" else "live"
    out["cache_status"] = state
    out["fetched_at"] = fetched_at
    return out


def fx_convert(amount, from_cur, to_cur):
    # Validate everything caller-controlled before any upstream I/O.
    if (from_cur, to_cur) not in (("USD", "TWD"), ("TWD", "USD")):
        raise ValueError("only USD<->TWD supported")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) \
            or not math.isfinite(amount) or amount < 0:
        raise ValueError("amount must be a finite number >= 0")
    fx = fx_usd_twd()
    rate = fx["rate"]
    result = amount * rate if from_cur == "USD" else amount / rate
    if not math.isfinite(result):
        raise ValueError("converted amount is too large (overflow)")
    return {"amount": amount, "from": from_cur, "to": to_cur,
            "rate_usd_twd": rate, "result": round(result, 4),
            "rate_date": fx["date"], "data_status": fx["data_status"],
            "fetched_at": fx.get("fetched_at")}


# --------------------------------------------------------------------------
# HTTP layer
# --------------------------------------------------------------------------
def authorized(headers):
    """Fail closed: only an exact proxy-secret match passes, except
    explicit local development (DEMO_MODE + ALLOW_DIRECT_ACCESS).
    A missing/blank secret never authorizes. Comparison is on bytes so
    a non-ASCII header yields 403 instead of raising TypeError."""
    if ALLOW_DIRECT and DEMO_MODE:
        return True
    if not (PROXY_SECRET or "").strip():
        return False
    sent = headers.get("X-RapidAPI-Proxy-Secret", "") if headers else ""
    if not isinstance(sent, str):
        return False
    return hmac.compare_digest(sent.encode("utf-8", "surrogatepass"),
                               PROXY_SECRET.encode("utf-8"))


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
                 "gateway_auth_configured": bool((PROXY_SECRET or "").strip())}


@route("/v1/holidays")
def holidays(q):
    raw = q.get("year", [str(taipei_today().year)])[0]
    if not re.fullmatch(r"\d{4}", str(raw)):
        raise ValueError("year must be a 4-digit year")
    year = int(raw)
    if not 2000 <= year <= 2100:
        raise ValueError("year must be between 2000 and 2100")
    return 200, {**holidays_for_year(year), "attribution": ATTRIBUTION["holidays"]}


@route("/v1/holidays/check")
def holidays_check(q):
    if "date" not in q:
        raise ValueError("missing required query parameter: date (YYYY-MM-DD)")
    iso = q["date"][0]
    parse_iso_date(iso)
    return 200, {**holiday_check(iso), "attribution": ATTRIBUTION["holidays"]}


@route("/v1/holidays/next")
def holidays_next(q):
    from_iso = q.get("from", [taipei_today().isoformat()])[0]
    parse_iso_date(from_iso, field="from")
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
    # Socket read timeout (headers + request line): slow-loris
    # connections are dropped instead of holding a worker forever.
    timeout = SOCKET_TIMEOUT_SECONDS

    def do_HEAD(self):  # uptime pingers / Render health checks
        if urllib.parse.urlparse(self.path).path.rstrip("/") in ("", "/health"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "public, max-age=60")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.send_response(404); self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path, query = parsed.path.rstrip("/") or "/", urllib.parse.parse_qs(parsed.query)
        public = path == "/health"
        if not public and not authorized(self.headers):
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
        except UpstreamError as exc:  # upstream fault, not caller's input
            return self._send(502, {"error": f"upstream unavailable: {exc}",
                                    "data_status": "unavailable"})
        except (KeyError, ValueError) as exc:
            return self._send(400, {"error": str(exc)})
        except Exception as exc:  # upstream failure with no stale cache
            return self._send(502, {"error": f"upstream unavailable: {exc}",
                                    "data_status": "unavailable"})
        self._send(status, body, public=public)

    def _send(self, status, body, public=False):
        # allow_nan=False: never emit non-standard JSON Infinity/NaN.
        data = json.dumps(body, ensure_ascii=False,
                          allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if status != 200:
            cache_control = "no-store"
        elif public:
            cache_control = "public, max-age=60"
        else:
            # Authenticated/paid responses must never enter a shared
            # cache that could replay them without gateway auth.
            cache_control = "private, max-age=300"
        self.send_header("Cache-Control", cache_control)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # keep logs clean; host platform logs requests
        pass


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer with a hard concurrency bound: at most
    max_connections handler threads exist; excess connections are
    closed immediately instead of spawning unbounded threads, and
    every accepted socket gets a read timeout before its thread runs."""
    daemon_threads = True
    request_queue_size = 128

    def __init__(self, server_address, handler_class,
                 max_connections=None, socket_timeout=None):
        self.max_connections = max_connections or MAX_CONNECTIONS
        self.socket_timeout = socket_timeout or SOCKET_TIMEOUT_SECONDS
        self._slots = threading.BoundedSemaphore(self.max_connections)
        super().__init__(server_address, handler_class)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            try:
                request.close()
            except OSError:
                pass
            return
        try:
            request.settimeout(self.socket_timeout)
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


def main():
    validate_config()  # fail closed: refuse unauthenticated production
    port = int(os.environ.get("PORT", "8080"))
    BoundedThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
