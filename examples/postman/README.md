# Postman — Taiwan Open Data API

> **DEPLOY GATE — v1.2.1 is local-only and NOT deployed.** This collection contains ten requests; the deployed API has seven endpoints. Share this collection only after deploying v1.2.1 and passing strict smoke tests.

Try the API without writing code. Two files, generated from
`api-manifest.json` + `openapi.json` by `tools/build_postman.py`
(do not hand-edit them; they are parity-tested offline):

- `taiwan-open-data.postman_collection.json` — all ten endpoints,
  job-first folders, coverage first.
- `taiwan-open-data.postman_environment.json` — template environment.
  **The key field ships empty on purpose.**

## Setup (2 minutes, key stays yours)

1. Postman → **Import** both files. Select the imported environment
   (top-right) — without it, `{{baseUrl}}`/`{{rapidApiKey}}` do not resolve.
2. Open the environment, find `rapidApiKey` (already marked **secret**),
   and paste your RapidAPI key into the **Current value only**.
   Leave the **Initial value empty**: Initial/shared values are what get
   exported, synced and shared — that is exactly how keys leak from
   shared collections and public workspaces. The collection itself only
   ever contains the reference `{{rapidApiKey}}`, never a value.
   After importing on another machine, re-check the variable is still
   marked secret; the secret flag does not always survive export/import.
3. Settings → set the request timeout to **90 s**. The free-tier host
   sleeps when idle and the first call can take ~50 s (cold start);
   Postman's default timeout would report a healthy API as broken.

## Send one request at a time — quota is real

Every Send can count against your RapidAPI plan (free tier: 100/month).
**Do not press "Run collection" to try it out** — that sends all ten
requests. Start with **0 · Start here → Check coverage first**, then the
one endpoint you need. A pre-request guard tries to stop a send when the
key is still empty (via `pm.execution.skipRequest()` where the client
supports it); treat it as a seatbelt, not a guarantee — check the key is
set before you send, especially in older Postman/Newman versions.

Each request's test script names what happened instead of a bare failure:
on 200 it checks `attribution` is present; on an error it checks the
`{error, code, retryable}` contract and logs status + code. Nothing
retries automatically — `retryable: true` means "may succeed later",
not "loop now". Error meanings: `../../docs/quickstart.md`.

## Before you share or commit anything

- Never export/share the environment after typing your key into an
  Initial value, and never paste the key into a request header, a saved
  example, or a script. Share the collection + empty template instead.
- If a key ever lands in a shared workspace, export or repo, rotate it
  in RapidAPI — deleting the copy does not un-share it.
- Prefer code? Zero-dependency Python/JS clients with caching and
  quota-safe retries live in `../sdk/` (see `../README.md`).
