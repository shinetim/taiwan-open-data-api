# Security & key handling — your key is a billing credential

The short version: **call this API from your server, keep the key in a
server-side secret, and send it only in the `X-RapidAPI-Key` header.**
The data itself is public open data; what a leaked key exposes is your
quota and, on plans with overage, your bill. Anyone holding the key can
spend both as if they were you.

## The one rule that prevents most leaks

Anything shipped to a browser or a mobile app is public by definition:
view-source, the network tab, or unpacking the app bundle reveals it.
Obfuscation, minification, and splitting the string do not change that.

- **Never** put the key in front-end JavaScript, a mobile/desktop app
  bundle, a public repository, a screenshot, a support message, or a
  URL you share. Framework variables meant for the browser (for example
  names starting `NEXT_PUBLIC_` or `VITE_`) are published into the
  bundle at build time — a key stored there is a published key.
- **Do** call from your own backend. Browser/app → your server → this
  API. Your server reads the key from an environment variable or secret
  manager (`RAPIDAPI_KEY` in every example here), adds the header, and
  returns only the answer your client needs.
- A proxy is not automatically safe: an unauthenticated proxy that
  forwards any request is an open relay spending your quota. Put your
  own auth and rate limit on it, allowlist only the endpoints and
  parameters your product uses, and cache answers (holidays/coverage
  daily, weather ~30 min, FX a few hours — see the quickstart). With
  caching, most client traffic should never reach the gateway at all.

This API's origin sends **no CORS headers**, so direct browser calls
are not a supported pattern; do not design around gateway behaviour
you have not verified in your own account. The server-proxy pattern
above is the supported one.

## Header only — never in the URL

RapidAPI can accept a key as a `?rapidapi-key=` query parameter. Do not
use that form with this API: URLs land in browser history, server and
proxy logs, analytics, and `Referer` headers, and get pasted into bug
reports. Every example here sends the key as the `X-RapidAPI-Key`
header over HTTPS, and your code should too.

## Storing and scoping the key

- Server environment variable or secret manager; local `.env` files
  belong in `.gitignore` from the first commit. Deleting a key from a
  later commit does **not** un-leak it — git history keeps it.
- Use a separate RapidAPI app/key per project and per environment
  (dev / staging / production). Separate keys make usage attributable
  and let you revoke one environment without breaking the others.
  Treat every key as able to spend against your account's
  subscriptions until RapidAPI tells you otherwise in your dashboard.
- CI: store the key as a masked CI secret, never echo it in build
  logs, and do not pass it as a command-line argument (process lists
  and shell history record arguments).
- GUI clients: Postman **Current value only** (never Initial/shared),
  Insomnia **private** environment only, Bruno **secret** variable —
  the collections in `examples/` are already set up this way.
- Rotate when a teammate with access leaves, when a laptop is lost,
  and on any suspicion of exposure — rotation is cheap, see below.

## Logs and support messages

Never log request headers or full URLs. If you must log requests, log
endpoint + parameters + status + time, with credentials redacted
first — `examples/redact_for_logs.py` is a tested copy-paste helper
for header dicts and URLs. The same rule applies to error reports and
support messages: endpoint, parameters (never your API key), status,
`code`, and the time with timezone reproduce a problem without secrets
(see `docs/status-and-support.md`). Do not send personal data in query
parameters either; no endpoint here needs any — dates, a city name,
and an amount are the whole input surface.

## If a key leaks: rotate first, clean up second

Deleting the commit, post, or screenshot does not revoke anything.
In this order:

1. In the RapidAPI Developer Dashboard, open the affected app's
   security/authorization page (label wording varies) and **add a new
   key**.
2. Deploy the new key to your server secret store; verify with one
   `/v1/coverage` call.
3. **Delete the leaked key** in the dashboard. Until this step, the
   leak is still live.
4. Check usage/overage in the dashboard for the exposure window and
   confirm your plan's overage setting and usage alerts.
5. Then clean up: purge the key from git history, logs, and posts,
   and fix the route it escaped by (front-end bundle, committed
   `.env`, log line, screenshot) so the new key does not follow it.

## What this API does on its side

- The origin is fail-closed: without the RapidAPI gateway's proxy
  secret, every `/v1` route returns `403 gateway_auth_required`
  (only `/health` is public, and it reveals no secrets). Calling the
  origin directly with your key does not work and is not supported.
- Error bodies never echo your key or upstream URLs; a `500` says
  `internal error` and nothing more.
- Authenticated responses carry `Cache-Control: private, max-age=300`
  and errors `no-store`, so shared caches must not replay a paid
  answer to someone without gateway auth.
- GET only; there is no write surface and nothing to submit.

What it cannot do: cap your overage (that is your RapidAPI plan
setting), revoke or rotate your key for you (dashboard only), or
protect a key after you publish it. Those three are yours — the
checklist below covers them.

## Pre-launch checklist

- [ ] Key exists only in a server secret store; searching the repo,
      the built front-end bundle, and CI logs finds no key material.
- [ ] Browser/app traffic goes through your authenticated, rate-limited,
      caching proxy — never directly to the gateway with the key.
- [ ] Key sent as `X-RapidAPI-Key` header over HTTPS; no `rapidapi-key`
      query parameter anywhere, including bookmarks and test scripts.
- [ ] Separate key per environment; dev key cannot spend production
      quota unnoticed.
- [ ] Logs redact headers/URLs (`examples/redact_for_logs.py` or
      equivalent); support templates say "never paste your key".
- [ ] Plan overage setting checked and usage alerts on, before launch.
- [ ] Rotation steps above are written where the on-call person will
      find them, and have been tried once with the dev key.
