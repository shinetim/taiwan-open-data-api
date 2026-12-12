# Scheme 7 — Taiwan Open Data API (RapidAPI)

English API over Taiwan government open data (OGDL-Taiwan-1.0):
holidays/workdays (DGPA) incl. `/v1/workdays/count` + `/v1/workdays/add`
(inclusive count, ±365 workdays, add also returns additive
`days_off_skipped` + `holidays_skipped` explaining why the date moved
— strictly between start/result, chronological, no extra call;
unknown years never guessed: count
returns `workdays:null`, add returns 503), 36-hour weather (CWA),
USD/TWD closing rate (CBC), plus `/v1/coverage` (authoritative
holiday years, source/dataset versions, cache last-refresh; peek-only for weather/FX, no secrets/URLs). 10 endpoints total.

- `app/main.py` — zero-dependency Python service (stdlib only)
- `tests/` — full suite: `python3 -m unittest discover -s tests`
- `fixtures/` — demo payloads, **must ship with the service** (Dockerfile
  copies them). Served only when `DEMO_MODE=1`, always flagged
  `data_status: "demo_fixture_not_live"`. If fixtures are missing in demo
  mode, or weather is called in production without `CWA_API_KEY`, the API
  returns an explicit **503** (`data_status: "unavailable"`) instead of
  silently serving stale demo data or a generic 502.
- `docs/quickstart.md` — subscriber quickstart (incl. cold-start note)
- `docs/public-changelog.md` — plain-language changelog (undeployed
  builds marked); `docs/CHANGELOG.md` — technical record + change policy
- `docs/status-and-support.md` — status signals, support boundaries,
  incident/deprecation communication templates (no SLA/uptime claims)
- `docs/versioning-and-deprecation.md` — versioning promise, breaking
  vs additive, deprecation lifecycle
- `docs/cookbook.md` + `examples/cookbook/` — five runnable jobs
  (Python + JavaScript, quota cost stated, tested vs local demo)
- `openapi.json` — import into RapidAPI Studio (replace server URL at deploy)
- `listing-copy.md` — listing text, pricing tiers, examples
- `tools/check_docs_drift.py` — drift guard: routes/OpenAPI/manifest/
  SDKs/Postman/Insomnia/Bruno/listing/docs must agree (paths, params,
  error codes, version); run by `tests/test_docs_drift.py`
- `hosting-owner-steps-kill.md` — internal owner notes (not in repo)
- `docs/RELEASE.md` — deploy sequence, smoke test, rollback
- `tools/predeploy_gate.py` — one-command gate before any deploy
- `Dockerfile` / `render.yaml` — deploy configs

Run locally: `DEMO_MODE=1 ALLOW_DIRECT_ACCESS=1 python3 -m app.main`
(Auth is fail-closed: outside DEMO_MODE the server refuses to start
without `RAPIDAPI_PROXY_SECRET` or with `ALLOW_DIRECT_ACCESS=1`, and
protected responses are `Cache-Control: private`.)
then `curl localhost:8080/v1/holidays/check?date=2026-10-09`

## Data status values

`live` (weather/fx from upstream; fx rejects CBC data older than 14 days),
`stale` (bounded stale-on-error copy, with `fetched_at`/`cache_status`;
never labelled live, expired forecast periods are dropped/503),
`bundled` (holidays 2026–2027 built in, incl. weekend named days and
observed/substitute days), `official_csv` (holidays from
`HOLIDAY_CSV_URL`, applied per year only when the CSV completely
covers that year), `weekends_only` (holiday year with no named data
yet — `data_complete:false`, weekday `is_workday` is `null`, not
assumed), `demo_fixture_not_live`, `unavailable` (502/503 error body).
Upstream payloads are validated before caching, so a bad 200 response
never displaces the last good data.

Bundled holidays cover **2026 and 2027** (2027: 17 weekday holidays
plus 7 weekend named days, 121 days off incl. weekends, no make-up
workdays; cross-year
`/v1/holidays/next` works). Refresh yearly via `HOLIDAY_CSV_URL` or by
adding the next DGPA year to `BUNDLED_HOLIDAYS`.

## Cold start (free host)

The free Render instance sleeps after ~15 minutes idle; the first call
after that can take **~50 seconds or more** to wake. This is a hosting
limit, not an API error: clients should use a timeout of at least
60–90s on the first call and retry once after a short wait (warm calls
are sub-second to ~1s). Do not keep-alive ping to bypass the free-tier
sleep. If revenue arrives, upgrade to a paid instance to remove it.
The same note is in `docs/quickstart.md` for subscribers.

Status: deployed API has seven data endpoints (last verified
2026-12-11); local v1.2.1 has ten data endpoints and is **not yet
deployed**. Ship only via the `docs/RELEASE.md` sequence (predeploy
gate → probe → commit the manifest-pinned tree → Render → strict smoke
→ Studio sync last) — never push a partial file subset. No
publish/spend done in the local optimization pass.
