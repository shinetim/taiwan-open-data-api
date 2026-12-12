# Insomnia — Taiwan Open Data API

> **DEPLOY GATE — v1.2.1 is local-only and NOT deployed.** This collection contains ten requests; the deployed API has seven endpoints. Share this collection only after deploying v1.2.1 and passing strict smoke tests.

Generated from `api-manifest.json` + `openapi.json` by
`tools/build_insomnia_bruno.py` (do not hand-edit the JSON; it is
parity-tested offline). Ten endpoints, coverage first.

## Setup (key stays private)

1. Insomnia → **Import** `taiwan-open-data.insomnia.json`.
2. Select the **"RapidAPI (private …)"** sub-environment (top-left
   environment picker). It inherits `baseUrl` from the Base Environment
   and ships `rapidApiKey` **empty on purpose** — paste your RapidAPI
   key there. Requests only ever contain the reference
   `{{ _.rapidApiKey }}`, never a value.
3. **Never export, sync, or commit that private environment after
   filling it.** Private environments are excluded from export/sync by
   default, but Insomnia will ask before including them — always say
   no. If you use Git Sync / Cloud Sync, confirm the private
   environment is not in the synced set before the first push; a key
   in Git history stays there even after you delete the file.
4. Set the request timeout to **90 s** (Settings → Request/Response):
   the free-tier host sleeps when idle and the first call can take
   ~50 s. A short timeout reports a healthy API as broken.

## Send one request at a time — quota is real

Every Send can count against your RapidAPI plan (free tier:
100/month). Start with **0 · Start here → Check coverage first**, then
the one endpoint you need. Do not run the whole collection to try it
out. Nothing retries automatically; `retryable: true` in an error
means "may succeed later", not "loop now". Error meanings:
`../../docs/quickstart.md`.

Optional `year`/`from` parameters ship **disabled** (omitted = current
year/today, so examples never age into empty demos); tick them to pin
a value.

## Honest limits

Prepared offline and parity-tested against the manifest; **not yet
import-tested in a live Insomnia** (parent deploy checklist). If the
environment picker does not show the private sub-environment after
import, create it by hand under Base Environment with
`rapidApiKey` set to your key and mark it private — the requests need
no changes. If a key ever lands in a sync/export/repo, rotate it in
RapidAPI; deleting the copy does not un-share it.

Prefer Bruno (files in Git) or Postman? See `../bruno/README.md` and
`../postman/README.md`. Prefer code? Zero-dependency Python/JS clients
live in `../sdk/`.
