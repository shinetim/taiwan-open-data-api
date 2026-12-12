# Taiwan Open Data API — Changelog

What changed, who it affects, and what you need to do — in that order.
Every entry is labelled **Breaking**, **Additive**, or **Fix**. If an entry
does not say you must act, you do not need to change code.

## UNRELEASED — prepared 2026-12-11, not yet deployed

Maintainer: replace "prepared" with the actual deploy date when each
version goes live, and remove this heading only then. Do not copy an
undeployed entry into the public listing as if it were released.

## Change policy (the contract)

- **Breaking** — removing/renaming a field or endpoint, tightening
  validation, changing a status code or response shape, or reducing quota.
  Announced here and in the RapidAPI listing **at least 30 days before**
  it takes effect, with the migration path in the same entry. Breaking
  changes ship only under a new major path (`/v2/...`); `/v1` behaviour is
  not silently redefined.
- **Additive** — new endpoint, new optional parameter, new response field.
  Existing code keeps working unchanged. Ignore fields you do not use;
  do not code against an exact field set.
- **Fix** — a bug corrected to match the documented contract. If a fix
  could break code that relied on the buggy behaviour, it is announced as
  Breaking instead.
- Error message text may improve without notice. Branch on HTTP status +
  `code` + `retryable`, never on message text.
- Deprecation, if ever needed, follows: announce here with a sunset date
  at least 30 days out → keep the old behaviour working until that date →
  remove only under a new major path. No endpoint is currently deprecated.
- Data changes are not API changes: a new DGPA holiday year, a revised
  official calendar, or a fresher CBC rate appears in `/v1/coverage`
  (`authoritative_years`, `official_csv_revision`, `last_refresh`), not as
  a version bump. Check coverage daily instead of watching this file for
  data freshness.

## [1.2.1] — prepared 2026-12-11 (deploy date: fill on release)

**Additive — no action required.**

- `GET /v1/workdays/add` now also returns `days_off_skipped` and
  `holidays_skipped` (named holidays strictly between the start and
  result dates, chronological even for negative `days`; start/result
  never counted, `days=0` skips nothing), so a delivery/SLA promise
  can explain why the date moved without extra calls. Existing fields
  are unchanged; ignore the new fields if you do not need them.
- `GET /v1/weather/cities` now carries `attribution`, like every other
  `/v1` data response.
- Weather/FX responses in demo mode now carry `cache_status:
  "demo_fixture"`, and `GET /v1/fx/convert` now carries `cache_status` —
  demo, live, and stale responses share one shape
  (`data_status` + `cache_status` + `fetched_at`).
- OpenAPI: every endpoint documents its 200 response schema (fields,
  types, nullability), not only its errors.
- Docs: quickstart examples are complete and labelled; listing examples
  are labelled trimmed. Example shapes are pinned by contract tests
  against real responses so docs cannot drift silently.
- Docs: trust/status pack — `docs/public-changelog.md` (plain-language
  changelog; prepared-but-undeployed builds and unrecorded dates marked
  honestly), support-boundary FAQ and degraded-upstream / stale-data /
  quota / breaking-change communication templates in
  `docs/status-and-support.md`, sunset dates never shortened. Support
  wording aligned everywhere: best-effort via RapidAPI messaging, no
  reply-time/fix-time promise, no SLA. No endpoint or field change.
- Docs: `docs/cookbook.md` + `examples/cookbook/` — five complete,
  runnable jobs in Python and JavaScript (delivery promise, FX
  snapshot with rate-source caveat, weather scheduling, calendar .ics
  export, quota budgeting), quota cost stated per recipe and executed
  against a local demo by the test suite. No endpoint or field change.
- Docs: the listing now tables all ten endpoints with their parameters
  (it previously named only four), OpenAPI states `required: false`
  explicitly on optional parameters, and an automated drift guard
  (`tools/check_docs_drift.py`, run in the test suite) fails the build
  if routes, OpenAPI, the manifest, both SDKs, Postman/Insomnia/Bruno,
  the listing, or the guides disagree on paths, parameters, error
  codes, or version. No behaviour change, so no version bump.

## [1.2.0] — prepared 2026-12-11 (deploy date: fill on release)

**Fix + Additive, with one narrow breaking edge — action only if you
parsed error bodies loosely or relied on HTML error pages.** The GET
contract is unchanged and the pre-existing `error` field is retained;
`code` and `retryable` are added fields. The one behaviour change is
non-GET methods: HTML error page → 405 JSON (below), disclosed here
before deployment rather than redefining `/v1` silently.

- Every error this service generates is one shape:
  `{"error": "...", "code": "...", "retryable": false}` with stable codes
  (`invalid_request`, `gateway_auth_required`, `not_found`,
  `method_not_allowed`, `internal_error`, `upstream_unavailable`,
  `service_unavailable`). RapidAPI gateway/auth/quota errors are generated
  by RapidAPI and may differ.
- Non-GET methods return 405 JSON (previously an HTML error page);
  `HEAD` is supported on `/health` only.
- Internal faults return a sanitized 500 `internal_error`; upstream
  network failures return 502 `upstream_unavailable`. Error bodies never
  echo internal exception text, upstream URLs, or keys.
- `api-manifest.json` is generated from the service code and lists every
  endpoint, its parameters, and the error codes it can return.

## [1.1.0] — prepared 2026-12-11 (deploy date: fill on release)

**Additive — no action required.**

- New `GET /v1/coverage`: authoritative holiday years, per-year data
  status, calendar revision hash, source/dataset names, and weather/FX
  cache `last_refresh`. Call it once a day before a payroll/scheduling
  batch; it never triggers an upstream refresh, so `last_refresh: null`
  means "not fetched since restart", not "fresh" and not an error.
- Unknown holiday years are never guessed: weekday status is `null` /
  workday-add returns 503 outside `authoritative_years`.

## Before 1.1.0

Initial deployed `/v1` surface — seven data endpoints: holidays
(`/v1/holidays`, `/check`, `/next`), weather (`/v1/weather/cities`,
`/forecast`), FX (`/v1/fx/usd-twd`, `/convert`), plus public `/health`
(not counted in the endpoint total). `/v1/coverage`,
`/v1/workdays/count`, and `/v1/workdays/add` are not in this baseline:
they arrive with the prepared 1.1.0–1.2.1 build above (ten data
endpoints total) and are not live until it deploys. Bundled holiday
years 2026–2027; weather/FX served live with bounded, labelled stale
fallback (limits in the quickstart freshness table).
