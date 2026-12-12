# Examples — start here

> ⚠️ Batch EV DEPLOY GATE (internal): this document describes ten
> endpoints; live is 7 until deploy (coverage + workdays/count +
> workdays/add are local-only, Batch EA). Do not publish/share as
> subscriber docs before then. Remove this banner only after deployment
> and smoke tests confirm all ten endpoints are callable with a
> subscriber key.

Ways in: Postman/Insomnia/Bruno collections for no-code tries, plus two
zero-dependency clients that are copy-paste ready. The key always
comes from the `RAPIDAPI_KEY` environment variable — never put it in code.

## 1. Full client (all ten endpoints) — `sdk/`

| Language | File | Needs |
|---|---|---|
| Python | `sdk/taiwan_open_data.py` | Python 3.8+, nothing to install |
| JavaScript | `sdk/taiwan-open-data.mjs` | Node 18.16+ (global `fetch`) |

```python
from taiwan_open_data import TaiwanOpenData, TaiwanOpenDataError
api = TaiwanOpenData()
print(api.coverage()["holidays"]["authoritative_years"])  # check first
try:
    print(api.holiday_check("2026-10-09")["is_workday"])  # False
except TaiwanOpenDataError as e:
    print(e.status, e.code, e.retryable)  # branch on these, not message text
```

```js
import { createClient } from "./taiwan-open-data.mjs";
const api = createClient();
console.log((await api.coverage()).holidays.authoritative_years);
console.log((await api.holidayCheck("2026-10-09")).is_workday); // false
```

Methods: `coverage · holidays · holidayCheck/holiday_check ·
nextHoliday/next_holiday · workdaysCount/workdays_count ·
workdaysAdd/workdays_add · weatherCities/weather_cities ·
weatherForecast/weather_forecast · fxUsdTwd/fx_usd_twd ·
fxConvert/fx_convert` (JavaScript camelCase, Python snake_case).

**Quota-safe rules built in** (every attempt can count against your plan):

- Required parameters are checked locally — a typo costs no request.
- HTTP answers are never retried, including `429`: auth, quota and
  bad-input failures do not fix themselves, and retrying burns quota.
  The 429's wait hint is not thrown away, though: errors carry
  `retry_after`/`retryAfter` + `rate_limit`/`rateLimit`, and the
  client records `last_rate_limit`/`lastRateLimit` after every
  answered request — see `docs/rate-limits-and-quota.md` for
  classifying rate-limit vs quota 429s before any manual retry.
- A timeout/network error (the ~50 s cold start) is retried exactly
  once, never in a loop. Timeout is 90 s on purpose.
- Answers are cached in memory (coverage/holidays daily, weather
  ~30 min, FX 1 h); `clearCache()` / `clear_cache()` resets, or pass
  `cache: false` / `cache=False` to manage caching yourself.
- One error type for API/network failures, with `status` /
  `code` / `retryable` (local misuse raises `ValueError` /
  `TypeError` before any request). `retryable`
  means "may succeed later unchanged" — wait and retry later, do not
  loop immediately.

These are example clients, not published packages: copy the file, pin
the copy you ship, and check `../docs/CHANGELOG.md` before upgrading.
Offline tests (fake transport, no quota): `tests/test_sdk_examples.py`
and `sdk/test_sdk.mjs` (`node --test`).

## 2. Coverage gate for batch jobs — `coverage_first_client.py`

Decides whether it is safe to run a payroll/shipping batch for given
years (authoritative years, stale warnings, demo-mode block) with one
`/v1/coverage` call. Exit 0 = safe, 2 = blocked. See
`../docs/quickstart.md` for the three-step start and
`../docs/status-and-support.md` for what coverage does and does not prove.

## 3. Polling change detector — `polling_change_detector.py`

No webhooks exist on this API; this tested helper diffs snapshots
ignoring `fetched_at`/`cache_status`/`last_refresh` (which move on
every refresh) while keeping `data_status`, plus quota math and
jittered backoff. Guide: `../docs/webhooks-and-polling.md`.

## 4. Postman (no code) — `postman/`

Import the collection + environment template, put your key in the
environment **Current value only** (secret; never Initial/shared), set a
90 s request timeout for the cold start, and send one request at a time —
running the whole collection costs ten requests of quota. Full guide:
`postman/README.md`.

## 5. Insomnia / Bruno (no code) — `insomnia/` · `bruno/`

Same ten endpoints, generated from the same manifest/OpenAPI as the
Postman collection. Insomnia: import the JSON, put your key in the
**private** sub-environment only, never export/sync it. Bruno: open
the `bruno/taiwan-open-data/` folder, select the `rapidapi`
environment, set `rapidApiKey` as a **secret** variable (name only in
the file — safe to commit). Both: 90 s timeout for the cold start,
one request at a time (running all ten sends ten requests before retries/reruns). Guides:
`insomnia/README.md`, `bruno/README.md`.

## 6. Version guard — `version_guard.py`

Pure functions, no network/quota: classify a `/v1/coverage` release
change (unchanged / additive-or-fix / major / unknown), check a path is
still on the major you coded against, and normalise unknown
`data_status` values to `"unknown"` instead of crashing or treating
them as live. Guide: `../docs/versioning-and-deprecation.md`.

## 7. Structured log record — `structured_log.py`

Pure functions, no network/quota: one allowlisted JSON record per
call (endpoint template, status, `code`, `data_status`/
`cache_status`/`fetched_at`, latency, quota headroom, your
correlation id) with derived level (error/warn/info); raw URLs,
headers and bodies never enter it, so keys cannot leak through it.
Guide: `../docs/observability-and-debugging.md` — RED metrics,
cold-start-aware alerts, debug decision tree, and the honest note
that the origin returns no server request id to look up.

## 8. Log redaction — `redact_for_logs.py`

Pure functions, no network/quota: `redact_headers()` and `redact_url()`
mask credential values by name (`X-RapidAPI-Key`, `Authorization`,
`rapidapi-key=` and friends) before anything reaches a log line or a
support message. Guide: `../docs/security-and-key-handling.md` — call
from your server, key in a server secret, header only, never in a
browser/app bundle or a URL.

## 9. Caching — the SDK cache, capped honestly

Both SDKs cache in memory per endpoint (coverage/holidays daily,
weather 30 min, FX 1 h; omitted year/from 1 h). Batch AT cap: a
`data_status: "stale"` answer is cached at most 60 s — a backoff,
not a full TTL, so recovery is not delayed — and
`demo_fixture_not_live` is never cached. Errors are never cached.
Guide: `../docs/caching.md` — TTL table, cache-key rules, and why
a shared CDN must never replay these `private` answers.

## 10. Cookbook — five complete jobs, Python + JavaScript

`cookbook/` holds runnable recipes (delivery promise with skipped
holidays, monthly FX snapshot with the honest rate-source caveat,
weather-aware scheduling, holiday .ics export, quota budgeting +
caching), each stating its quota cost and handling errors by
status/code. Run them against a local demo first (zero quota):
`RAPIDAPI_BASE=http://127.0.0.1:8080 RAPIDAPI_KEY=demo`. Guide:
`../docs/cookbook.md`. Executed against a local demo server by
`tests/test_cookbook.py`, so they cannot rot silently.
