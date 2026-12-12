# Taiwan Open Data English API — Quickstart

> ⚠️ Batch EV DEPLOY GATE (internal): this document describes ten
> endpoints; live is 7 until deploy (coverage + workdays/count +
> workdays/add are local-only, Batch EA). Do not publish/share as
> subscriber docs before then. Remove this banner only after deployment
> and smoke tests confirm all ten endpoints are callable with a
> subscriber key.

Taiwan holidays, weather and USD/TWD in JSON with English field names (weather descriptions and *_zh fields remain in Chinese).
One key, ten endpoints, no guessing: unknown years say so.
Forecast start/end times are Asia/Taipei local time; holiday date defaults use the Asia/Taipei date.

Base (via RapidAPI gateway):
`https://taiwan-open-data-english-api.p.rapidapi.com`
Free 100 req/mo · PRO $9 · ULTRA $19 · MEGA $49

## Start in three steps

**1. Check coverage first** (once a day, cache it). Copy-paste as-is —
replace only `YOUR_KEY` (first call may take ~50 s on a cold start, so
the timeout is 90 s on purpose):

```bash
curl --max-time 90 -H "X-RapidAPI-Key: YOUR_KEY" \
  "https://taiwan-open-data-english-api.p.rapidapi.com/v1/coverage"
```

You should see (trimmed):

```json
{"version": "1.2.1",
 "holidays": {"authoritative_years": [2026, 2027],
              "data_status_by_year": {"2026": "bundled", "2027": "bundled"}},
 "weather": {"last_refresh": null}, "fx": {"last_refresh": null}}
```

`last_refresh: null` here is normal before the first weather/FX call —
it means "not fetched since restart", not an error.

`holidays.authoritative_years` (currently 2026–2027) is the contract:
inside those years every day is known; outside, weekday status is
`null` / workday-add is `503` — never a guessed answer mid-batch.
Full zero-dependency clients for all ten endpoints (quota-safe: local validation, HTTP errors never retried, one cold-start retry, in-memory cache): `examples/sdk/taiwan_open_data.py` and `examples/sdk/taiwan-open-data.mjs` — see `examples/README.md`.
Prefer a GUI client? Postman `examples/postman/` (key in Current value only), Insomnia `examples/insomnia/` (key in the private environment only), or Bruno `examples/bruno/` (key as a secret variable, name only in files) — all 90 s timeout, one request at a time, running all ten sends ten requests before retries/reruns. Complete jobs (delivery promise, FX snapshot, weather scheduling,
.ics calendar export (re-import to update), quota budgeting) in Python + JavaScript:
`docs/cookbook.md` + `examples/cookbook/` — runnable against a
local demo at zero quota. Runnable coverage-gate example with the
decision logic unit-tested:
`examples/coverage_first_client.py`
(`RAPIDAPI_KEY=... python3 coverage_first_client.py 2026 2027`).

**2. Call what you need:**

```bash
BASE="https://taiwan-open-data-english-api.p.rapidapi.com"
curl --max-time 90 -H "X-RapidAPI-Key: YOUR_KEY" "$BASE/v1/holidays/check?date=2026-10-09"
curl --max-time 90 -H "X-RapidAPI-Key: YOUR_KEY" "$BASE/v1/weather/forecast?city=Taipei"
curl --max-time 90 -H "X-RapidAPI-Key: YOUR_KEY" "$BASE/v1/fx/convert?amount=100&from=USD&to=TWD"
curl --max-time 90 -H "X-RapidAPI-Key: YOUR_KEY" "$BASE/v1/workdays/count?from=2026-12-21&to=2026-12-27"
```

First one returns (complete, not trimmed):

```json
{"date": "2026-10-09", "weekday": "Friday", "is_holiday": true,
 "is_workday": false, "is_makeup_workday": false,
 "name_en": "National Day (observed)", "data_status": "bundled",
 "data_complete": true,
 "attribution": "Source: Directorate-General of Personnel Administration (DGPA), Executive Yuan, Taiwan — data.gov.tw dataset 14718, Open Government Data License v1.0 (OGDL-Taiwan-1.0)."}
```

Python (complete; needs `pip install requests`):

```python
import os, requests
r = requests.get(
    "https://taiwan-open-data-english-api.p.rapidapi.com/v1/holidays/check",
    params={"date": "2026-10-09"},
    headers={"X-RapidAPI-Key": os.environ["RAPIDAPI_KEY"]}, timeout=90)
r.raise_for_status(); print(r.json()["is_workday"])  # False
```

JavaScript (complete; Node 18.16+, save as `.mjs` for top-level `await`):

```js
const r = await fetch(
  "https://taiwan-open-data-english-api.p.rapidapi.com/v1/holidays/check?date=2026-10-09",
  {headers: {"X-RapidAPI-Key": process.env.RAPIDAPI_KEY},
   signal: AbortSignal.timeout(90000)});
const body = await r.json();
if (!r.ok) throw new Error(body.code);
console.log(body.is_workday); // false
```

### Which endpoint for which job?

| Job | Endpoint | Cache |
|---|---|---|
| Is this date a workday? | `/v1/holidays/check?date=` | daily |
| Payroll / shipping batch | `/v1/coverage` first, then `/v1/workdays/count`, `/v1/workdays/add` | daily |
| Delivery / SLA promise you must explain | `/v1/workdays/add?date=&days=` — read `holidays_skipped` + `days_off_skipped` | daily |
| Full holiday list for a year | `/v1/holidays?year=` | daily |
| Next holiday for a banner | `/v1/holidays/next` | daily |
| Weather widget | `/v1/weather/forecast?city=` (English name; `/v1/weather/cities` lists them) | ~30 min |
| Price conversion | `/v1/fx/convert?amount=&from=&to=` | a few hours |
| Rate display only | `/v1/fx/usd-twd` | a few hours |

**Explaining a promised date (no extra calls).** `/v1/workdays/add`
returns `days_off_skipped` (every non-workday strictly between the
start and result dates — weekends plus named holidays; the start and
result dates themselves are never counted, and `days=0` skips nothing)
and `holidays_skipped` (the named holidays among them, chronological
even for negative `days`). Example: `date=2026-12-24&days=1` lands on
`2026-12-28` with `days_off_skipped: 3` and `holidays_skipped` naming
Constitution Day 2026-12-25 — enough to tell a customer *why* the date
moved, in the same one quota unit. `holidays_skipped` is a named
subset of `days_off_skipped`, not an extra delay on top of it — a
named holiday falling on a weekend is still one skipped day. This is
a calendar explanation, not
a carrier commitment: your cut-off time and transit rules stay yours.

**3. Read `data_status` on holiday, weather and FX responses.** That one field tells you
exactly what you are holding:

| `data_status` | Meaning |
|---|---|
| `live` | Fresh upstream data (weather / FX) |
| `stale` | Upstream failing; bounded cached copy, `fetched_at` says how old |
| `bundled` / `official_csv` | Holiday year source (built-in / DGPA calendar) |
| `weekends_only` | Year not yet published — named holidays unknown |
| `demo_fixture_not_live` | Demo only, never production data |

Every `/v1` data response carries `attribution`. Weather and FX
responses (including `/v1/fx/convert`) always carry the same three
freshness fields — `data_status`, `cache_status`
(`hit`/`miss`/`stale`, or `demo_fixture` in demo mode) and
`fetched_at` — so demo, live and stale shapes do not differ.

## Freshness, stated plainly

| Data | Cache | Stale limit | Then |
|---|---|---|---|
| Weather | 30 min | served `stale` up to 6 h | `503`, expired forecast never posed as live |
| FX (CBC close) | 1 h | served `stale` up to 3 days | rate older than 14 days rejected outright |
| Holidays (DGPA) | 24 h | served `stale` up to 7 days | bundled years only, labelled in `/v1/coverage` |

Two different ages, kept separate: **cache age** (`last_refresh` /
`fetched_at` — when we last fetched) vs **source age** (e.g. the FX
rate's own `date`). A fresh fetch of an old rate is still an old rate,
which is why FX has both a 3-day stale-cache limit and a 14-day
rate-age rejection.
`/v1/coverage` also reports each source/dataset, calendar version
(`official_csv_revision` content hash), and cache `last_refresh`.
It never triggers a weather/FX refresh — so `last_refresh: null`
means "not fetched since restart", not "fresh". Check `fetched_at`
on the data response itself.

## Two things worth knowing

- **Cold start.** Free-tier host sleeps when idle; the first call can
  take ~50 s. Set a 60–90 s timeout, retry **once** after a timeout,
  never in a tight loop. Calls handled while the instance remains
  warm avoid that startup delay; holiday responses are
  cacheable in your own client cache (`Cache-Control: private, max-age=300` — private, so shared caches must not replay a paid answer).
- **Quota.** Overage is billed by your RapidAPI plan and cannot be
  capped by this API. Cache client-side (coverage/holidays daily,
  weather ~30 min, FX a few hours) and check your plan's overage
  setting and usage alerts before production. A `429` can be the
  5 req/sec rate limit **or** the monthly quota wall — they need
  opposite responses; `docs/rate-limits-and-quota.md` classifies
  them from the `x-ratelimit-*` / `Retry-After` headers, with
  budget arithmetic and the one-retry recipe. There are **no webhooks** and no ETag/304 support — `docs/webhooks-and-polling.md` gives the poll schedule per data type, change detection that ignores `fetched_at`-only refreshes, and failure backoff.

## Errors

Every error this service generates is the same shape — branch on
status + `code`, never on message text (RapidAPI gateway/auth/quota
errors are generated by RapidAPI and may differ): `{"error": "...", "code": "...", "retryable": false}`

| Status | `code` | Retry? | Meaning |
|---|---|---|---|
| 400 | `invalid_request` | No — fix input | Bad/missing parameter |
| 403 | `gateway_auth_required` | No | Call via the RapidAPI gateway |
| 404 | `not_found` | No | Unknown path (revealed only after auth) |
| 405 | `method_not_allowed` | No | GET only |
| 500 | `internal_error` | No | Unexpected fault; internals not exposed |
| 502 | `upstream_unavailable` | Later | Live upstream failed/unusable |
| 503 | `service_unavailable` | Later | Not configured / outside coverage — check `/v1/coverage` |

### If the first call fails

| Symptom | Likely cause | Fix |
|---|---|---|
| Hangs ~50 s then works | Cold start (free-tier host sleeps) | Keep 90 s timeout; retry once, never in a tight loop |
| `403 gateway_auth_required` | Called the origin directly, or key header missing | Use the RapidAPI gateway URL above + `X-RapidAPI-Key` |
| `400 invalid_request` | Bad/missing parameter (e.g. `amount=abc`) | Fix input; do not retry unchanged |
| `503` on a future year | Year outside `authoritative_years` | Check `/v1/coverage`; unknown years are never guessed |
| `429` | Rate limit (5/sec) **or** monthly quota — same code, opposite fixes | Classify from headers first: `docs/rate-limits-and-quota.md`; never retry in a loop |
| Weather text is Chinese | Source text is Chinese; numbers are language-neutral | Use numeric fields; display text as-is or map it yourself |

Full machine-readable contract: `api-manifest.json` (generated from
the service code; OpenAPI error responses match it per endpoint).

Weather descriptions remain Chinese source text; numeric fields are
language-neutral. Attribution (OGDL-Taiwan-1.0) is in every `/v1` data response.
Not affiliated with or endorsed by the Taiwan government.

## Changes & status

`docs/CHANGELOG.md` labels every change Breaking / Additive / Fix with
the notice policy (breaking changes: 30+ days' notice, new major path).
`docs/versioning-and-deprecation.md` explains the three versions
(path `/v1` vs release vs data), what counts as breaking, and the
tolerant-reader rules (unknown fields/enum values) with a copy-paste
guard in `examples/version_guard.py`. `docs/security-and-key-handling.md` covers keeping your key server-side
(never in a browser/app bundle or a URL), the authenticated caching
proxy pattern, log redaction, and the rotate-first leak playbook.
`docs/caching.md` gives the per-endpoint TTL table and the five
caching traps (errors, stale/demo, key parameters, per-amount FX,
shared caches) with the SDKs' stale=60 s-backoff / demo-uncached
rule. `docs/observability-and-debugging.md` gives the one-structured-record-per-call
logging, RED metrics, alert thresholds and symptom decision tree
(with a tested `examples/structured_log.py`; the origin returns no
server request id, so your correlation id joins your logs only).
`docs/status-and-support.md` explains what `/health` and `/v1/coverage`
do and do not prove — there is no separate status page, no published
uptime figure, and no SLA; data freshness is always on the response
itself (`data_status` / `fetched_at`).
