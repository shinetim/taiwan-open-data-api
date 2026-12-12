> ⚠️ Batch EA DEPLOY GATE (internal, do not paste): this copy claims all
> ten endpoints incl. /v1/coverage + /v1/workdays/count + /v1/workdays/add,
> which are local-only. Live was 7 endpoints as last verified (batchCT,
> 2026-12-11). Paste this copy to RapidAPI Studio ONLY after deploy +
> smoke test confirms all three added endpoints live; until then the
> live listing must not claim ten endpoints. Batch FK: publish FAQ answers
> referencing documentation guides only after same-session verification
> that each referenced guide is deployed and accessible through a
> buyer-facing link; otherwise hold those answers.

# RapidAPI listing copy — Taiwan Open Data API

**Name:** Taiwan Open Data API — Holidays, Weather, USD/TWD
**Category:** Data / Weather / Finance (pick closest in Studio)
**Short description:** API with English field names for Taiwan's official public holidays & workday checks (2026-2027), 36-hour weather forecasts for all 22 counties/cities, and the central bank's daily USD/TWD closing rate. Built on Taiwan government open data (OGDL v1.0) with attribution in every /v1 data response.

## Long description
Building an app for Taiwan users, expats, travelers, or cross-border commerce? Taiwan's government publishes excellent open data — but in Chinese, across three different portals, in three different formats. This API normalizes it into JSON with English field names behind one key (weather descriptions and *_zh fields remain in Chinese, as noted below):

- **Public holidays & workdays** — official DGPA government work calendar: holiday list with English names, "is this date a workday?" checks, next-holiday lookup, make-up workdays, plus a workday calculator (count working days in a range, add/subtract N working days with `holidays_skipped`/`days_off_skipped` explaining why a delivery/SLA date moved — unknown future years are flagged, never guessed). Useful for checking holiday dates when planning schedules, payroll calendars, shipping cut-offs and leave. Check /v1/coverage for supported holiday years. Taiwan's calendar cannot be derived by formula (observed holidays shift yearly) — this is the official data.
- **Weather** — Central Weather Administration 36-hour forecast for all 22 counties/cities, queried by English county/city name (Taipei, Kaohsiung, Hualien…), with rain probability and min/max temperatures as numbers, not strings. Forecast start/end times are Asia/Taipei local time; holiday date defaults use the Asia/Taipei date. Weather descriptions and fields ending in `_zh` are returned in Chinese.
- **Coverage check** — `GET /v1/coverage` tells you exactly which holiday years are authoritative (currently 2026–2027, official DGPA calendar), the calendar version, and when weather/FX data last refreshed — so you can check supported coverage before starting a payroll or scheduling run. Unknown future years are flagged, never guessed.
- **USD/TWD** — Central Bank of the Republic of China (Taiwan) daily interbank closing rate plus a convert endpoint. The official reference rate, not a scraped bank board. The FX rate is the CBC daily closing reference rate for information and estimation — it is not a bank transaction rate (your bank/provider will apply its own rate and fees) and not a tax-filing rate; confirm the rate your filing or contract prescribes.

## Endpoints (all ten — `?` = optional parameter)
| Endpoint | Parameters | What you get |
|---|---|---|
| GET /v1/coverage | — | Authoritative holiday years, source versions, last refresh |
| GET /v1/holidays | year? | Public holidays for a year (default: current year in Asia/Taipei) |
| GET /v1/holidays/check | date | Is this date a holiday/workday in Taiwan? |
| GET /v1/holidays/next | from? | Next public holiday after a date (default: today in Asia/Taipei) |
| GET /v1/workdays/count | from, to | Working days in a date range (inclusive) |
| GET /v1/workdays/add | date, days? | Add N working days (default: 1) + `holidays_skipped`/`days_off_skipped` explanation |
| GET /v1/weather/cities | — | The 22 supported counties/cities (English names) |
| GET /v1/weather/forecast | city? | 36-hour forecast by city (default: Taipei) |
| GET /v1/fx/usd-twd | — | CBC daily official USD/TWD closing rate (check the rate date and freshness/status fields) |
| GET /v1/fx/convert | amount, from?, to? | Convert USD/TWD using the central bank's daily reference rate for estimates; confirm the rate your transaction, filing or contract requires |

Honest notes: data is public open data — you pay for normalization, English fields, caching and one-key convenience (no SLA or uptime guarantee on any plan), not exclusivity. Weather text descriptions remain in Chinese (source data), as do the *_zh fields; numeric fields are language-neutral. Holiday names are provided in English for mapped official holidays — an unmapped upstream holiday note can remain in Chinese in name_en, so treat name_zh as the source of truth for the official name. Every /v1 data response carries source attribution as the license requires. This API is not affiliated with or endorsed by the Taiwan government. The free-tier origin sleeps when idle. The first call after idle can take about 50 seconds. Use a 60–90 second timeout; after a timeout, retry once, never in a tight loop.

## Pricing tiers (RapidAPI BASIC/PRO/ULTRA/MEGA)
| Plan | Price | Quota | Overage | Net after 25% RapidAPI fee* |
|---|---|---|---|---|
| BASIC | Free | 100 req/mo | hard limit | — |
| PRO | US$9/mo | 5,000 req/mo | US$0.002/req | US$6.75/sub |
| ULTRA | US$19/mo | 50,000 req/mo | US$0.001/req | US$14.25/sub |
| MEGA | US$49/mo | 500,000 req/mo | US$0.0005/req | US$36.75/sub |

*Before PayPal payout fees. US$20/mo target ≈ 3× PRO or 2× ULTRA subscribers.
Rate limit: 5 req/sec per subscriber (origin is cache-backed; cache TTLs: weather 30 minutes, FX 1 hour, holidays 24 hours — stale-data limits below still apply).

## Docs examples (trimmed — `…` marks omitted fields; full shapes in the quickstart)
```
GET /v1/holidays/check?date=2026-10-09
→ {"date":"2026-10-09","weekday":"Friday","is_holiday":true,"is_workday":false,
   "name_en":"National Day (observed)","attribution":"Source: DGPA…"}

GET /v1/weather/forecast?city=Taipei
→ {"city_en":"Taipei","city_zh":"臺北市","forecast_periods":[
     {"start":"2026-12-11 12:00:00","weather":"多雲",
      "precipitation_probability_percent":10,
      "min_temperature_c":19,"max_temperature_c":24}],"attribution":"Source: CWA…"}

GET /v1/coverage
→ {"version":"1.2.1","holidays":{"authoritative_years":[2026,2027],
   "data_status_by_year":{"2026":"bundled","2027":"bundled"},...},
   "weather":{...,"last_refresh":"..."},"fx":{...}}

GET /v1/fx/convert?amount=100&from=USD&to=TWD
→ {"amount":100,"from":"USD","to":"TWD","rate_usd_twd":33.008,"result":3300.8,
   "attribution":"Source: CBC…"}
```

## FAQ for listing
- **Is the data official?** Yes — DGPA, CWA and CBC open data under OGDL-Taiwan-1.0; attribution included per license.
- **Which years are covered?** Currently 2026–2027. Call `/v1/coverage`: `authoritative_years` lists every year with complete named-holiday + make-up-workday data, and is the contract for current coverage. No date is promised for adding another year. Outside those years the API says unknown instead of guessing.
- **How fresh?** Weather responses are cached for up to 30 minutes. FX data comes from CBC. Holiday data follows the official DGPA calendar for the authoritative years reported by `/v1/coverage`. Check the freshness and status fields returned by the relevant endpoint and the stale-data limits below, rather than assuming a refresh happened.
- **How stale can data be?** Never silently. Weather is served
  `stale` (labelled, with `fetched_at`) for at most 6 hours, FX at
  most 3 days and any rate over 14 days old is rejected, holiday CSV
  at most 7 days before falling back to bundled years — all visible
  in `/v1/coverage`. A tested coverage-first client example ships in
  the docs so batches check years/freshness before they run.
- **How do I avoid overage charges?** Cache responses client-side: holidays/coverage change at most daily (call `/v1/coverage` once a day, not per request), weather ~30 min, FX a few hours; retry once after a timeout, never in a tight loop; and check your plan's overage setting + usage alerts in the RapidAPI dashboard. Overage billing is controlled by your RapidAPI plan, not by this API. A `429` is either the 5 req/sec rate limit or the monthly quota wall — the docs' rate-limits-and-quota guide classifies them from the gateway headers so you never retry an exhausted quota. No webhooks and no ETag/304 — the webhooks-and-polling guide gives the honest poll schedule (daily holidays, 30-min weather, hours for FX) with a tested change detector, so freshness never costs more quota than the data's own speed.
- **What do errors look like?** One shape for errors this service generates; RapidAPI gateway/auth/quota errors, including 429 responses, may differ: `{"error": "...", "code": "invalid_request", "retryable": false}`. Branch on HTTP status + stable `code` (400 invalid_request · 403 gateway_auth_required · 404 not_found · 405 method_not_allowed · 500 internal_error · 502 upstream_unavailable · 503 service_unavailable); `retryable` tells you whether retrying later unchanged can succeed. Per-endpoint error lists are in the OpenAPI spec.
- **Will an update break my code?** `/v1` is never silently redefined: breaking changes ship only under a new major path (`/v2/...`) with 30+ days' notice and a migration path in the changelog; additive changes (new field/endpoint) keep existing code working. Read fields tolerantly — ignore unknown fields and treat unknown `data_status` values as unknown, not live. The versioning guide separates path/release/data versions and ships a copy-paste guard (`examples/version_guard.py`). No endpoint is currently deprecated and there is no `/v2` today.
- **Can I call this from my website/app directly?** Not with your key in the browser/app — anything shipped to a client is public, and whoever holds the key can spend your quota/overage. Call from your own server (key in a server secret, sent as the `X-RapidAPI-Key` header, never in a URL) behind your own auth, rate limit and cache. The docs' security-and-key-handling guide gives the proxy pattern, log-redaction helper and rotate-first leak playbook; the origin sends no CORS headers, so direct browser calls are not a supported pattern.
- **How do I cache without serving stale data as live?** Cache only 200s behind your own auth (answers are `Cache-Control: private` — never a shared CDN), key on every parameter, cap omitted-year/next-holiday at 1 h, cache the FX rate hourly instead of per amount, and treat a `stale`-labelled answer as a 60-second backoff, not a full TTL; demo data is never cached. The docs' caching guide gives the per-endpoint TTL table (holidays/coverage daily, weather 30 min, FX 1 h) the example SDKs implement, so a thousand viewers cost one poller's quota. No ETag/304 or webhooks — freshness is TTL plus `data_status`/`fetched_at` on the response.
- **How do I debug my integration?** Log one structured record per call (endpoint, status, `code`, `data_status`/`fetched_at`, latency, quota headroom) — the docs' observability-and-debugging guide ships a tested helper, RED metric labels that cannot explode, cold-start-aware alert thresholds, and a symptom decision tree separating your code, your cache, gateway auth/quota, origin cold start, and upstream stale. Honest limit: the origin returns no server request id, so a correlation id joins your logs only; support reproduces from endpoint + parameters + status/code + freshness + time.
- **Support:** best-effort via RapidAPI messaging only — no reply-time or fix-time promise and no SLA on any plan. Support never asks for your API key, password, or payment details and never moves you off RapidAPI; quota, overage caps and plan changes are controlled by RapidAPI, not this API; refunds run through RapidAPI Support and need the provider's agreement (full boundaries in the status-and-support guide).
- **What changed / is it down?** Changelog labels every change Breaking/Additive/Fix (breaking: 30+ days' notice, new major path). No separate status page and no SLA — `/health` proves the process is up, `/v1/coverage` proves gateway auth + data coverage, and every weather/FX response carries its own freshness (`data_status`, `fetched_at`). We publish no uptime percentage we do not independently measure. The plain-language public changelog labels every version Breaking/Additive/Fix with honest dates — prepared-but-undeployed builds are marked as such, never presented as live.
