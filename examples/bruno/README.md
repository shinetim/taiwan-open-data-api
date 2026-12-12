# Bruno — Taiwan Open Data API

> **DEPLOY GATE — v1.2.1 is local-only and NOT deployed.** This collection contains ten requests; the deployed API has seven endpoints. Share this collection only after deploying v1.2.1 and passing strict smoke tests.

A plain-text Bruno collection (one `.bru` file per request, diffable in
Git), generated from `api-manifest.json` + `openapi.json` by
`tools/build_insomnia_bruno.py` (do not hand-edit; parity-tested
offline). Ten endpoints, coverage first, in `taiwan-open-data/`.

## Setup (secret by construction)

1. Bruno → **Open Collection** → choose the `taiwan-open-data/` folder.
2. Select the **rapidapi** environment (top-right). `baseUrl` is
   already set; `rapidApiKey` is declared under `vars:secret`, so the
   file contains **only the name** — click the variable in the
   environment editor and paste your RapidAPI key there. Bruno keeps
   secret values in its local store, never in the `.bru` file, so the
   folder is safe to commit as-is.
3. Do **not** paste the key into a request header, a plain `vars`
   entry, or a `.env` you commit. A defensive `.gitignore` already
   blocks `.env*` (except the empty `.env.sample`) and `*.local.bru`;
   keep it. If a key ever lands in Git history, rotate it in RapidAPI
   — deleting the file does not remove it from history.
4. Set the request timeout to **90 s** if your Bruno version exposes
   it: the free-tier host sleeps when idle and the first call can take
   ~50 s (cold start).

## Send one request at a time — quota is real

Every Send can count against your RapidAPI plan (free tier:
100/month). Start with **0 · Start here → Check coverage first**, then
the one endpoint you need. Do **not** use "Run collection"/`bru run`
on the whole folder to try it out — that sends all ten requests (before any retries/reruns).
Each request carries a pre-request guard that throws when the key is
empty, and tests that require HTTP 200 + `attribution` (a well-shaped
error still fails, on purpose). Nothing retries automatically;
`retryable: true` means "may succeed later", not "loop now". Error
meanings: `../../docs/quickstart.md`.

Optional `year`/`from` parameters ship **disabled** (`~year` in the
file; omitted = current year/today, so examples never age); enable
them in the Params tab to pin a value.

## Honest limits

Prepared offline and parity-tested against the manifest; **not yet
opened in a live Bruno** (parent deploy checklist — verify the
`vars:secret` value stays out of the file after saving, the empty-key
guard blocks the send, and the tests run). Newer Bruno versions may
offer to convert collections to the OpenCollection YAML format; that
conversion is yours to accept — the `.bru` files here remain the
tested source.

CLI note: the desktop secret store does not automatically carry into `bru run`/CI — supply the key through your CI secret store there, never a committed file.

Prefer Insomnia or Postman? See `../insomnia/README.md` and
`../postman/README.md`. Prefer code? Zero-dependency Python/JS clients
live in `../sdk/`.
