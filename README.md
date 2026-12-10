# Scheme 7 — Taiwan Open Data API (RapidAPI)

English API over Taiwan government open data (OGDL-Taiwan-1.0):
holidays/workdays (DGPA), 36-hour weather (CWA), USD/TWD closing rate (CBC).

- `app/main.py` — zero-dependency Python service (stdlib only)
- `tests/test_api.py` — 11 fixture tests: `python3 -m unittest discover -s tests`
- `fixtures/` — demo payloads (DEMO_MODE=1, clearly flagged in responses)
- `openapi.json` — import into RapidAPI Studio (replace server URL at deploy)
- `listing-copy.md` — listing text, pricing tiers, examples
- `hosting-owner-steps-kill.md` — hosting, owner steps, kill criteria
- `Dockerfile` / `render.yaml` — deploy configs (not deployed)

Run locally: `DEMO_MODE=1 ALLOW_DIRECT_ACCESS=1 python3 -m app.main`
then `curl localhost:8080/v1/holidays/check?date=2026-10-09`

Status: built locally 2026-12-11. Not registered, not deployed, not listed.
Before launch: refresh bundled holidays from official DGPA CSV
(HOLIDAY_CSV_URL), set CWA_API_KEY + RAPIDAPI_PROXY_SECRET.
