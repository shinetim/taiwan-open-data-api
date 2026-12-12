# Release runbook — Taiwan Open Data API

One page. If a step fails, stop; do not improvise around the gate.

## What is shipping

Local **v1.2.1, 10 endpoints**, additive/fix only (1.1.0 coverage,
1.2.0 error shape, 1.2.1 attribution/docs — see `CHANGELOG.md`).
Deployed today (provisional): the auth/FX fix on the initial surface.
`deploy-manifest.json` pins every commit-ready file by sha256 and
lists changed/new files vs the stale Dec-10 zip (never deploy the
zip). There is no local git history, so the exact deployed commit is
recorded by the deployer in step 2 — that record is the rollback key.

## Before deploy (local, one command)

```bash
python3 tools/predeploy_gate.py   # secrets, packaging, manifest,
                                  # OpenAPI lint, drift guard, tests
```

Any file edited after the gate (including the CHANGELOG date) means:
re-run `python3 tools/build_deploy_manifest.py`, then the gate again.
Hash drift = a newer change landed; review it, don't just re-pin.

## Deploy sequence (parent, browser)

1. Probe live first: `GET /health` (version?), `GET /v1/coverage`
   via gateway (200 or 404?), direct origin access (403?). Record
   what is actually live before claiming anything.
2. Record rollback anchors: current Render deploy id + commit,
   current env var **names** present (never values in notes),
   RapidAPI listing/OpenAPI snapshot.
3. Commit exactly the `commit_ready_files` in `deploy-manifest.json`
   **plus `deploy-manifest.json` itself** (it cannot hash itself).
   `.gitignore` is a seatbelt, not proof: inspect the actual staged
   diff (`git status` + `git diff --cached --stat`) — no `.env*`
   (except `.env.sample`), no zip, no internal notes, and nothing
   already-tracked that should not be. Record the commit SHA; the
   manifest is only meaningful bound to that SHA + Render deploy id.
4. Push → Render deploy. Confirm env names exist:
   `RAPIDAPI_PROXY_SECRET`, `CWA_API_KEY`, `HOLIDAY_CSV_URL`
   (`render.yaml` declares them `sync: false`; values stay in Render).
5. Smoke from outside (secrets via env only, never in the script):

   ```bash
   ORIGIN_BASE_URL=... RAPIDAPI_BASE_URL=... RAPIDAPI_KEY=... \
   RAPIDAPI_HOST=... python3 tools/postdeploy_smoke.py
   ```

   All checks must PASS with none skipped: health version 1.2.1,
   direct-access 403, gateway coverage/FX-date/weather-Taipei,
   400 error shape, no-key rejection.
6. Only then sync RapidAPI Studio: OpenAPI import, listing copy
   (10-endpoint table), quotas/prices re-verified in Studio.
   Update `CHANGELOG.md` UNRELEASED → real deploy date, re-pin
   manifest, re-run gate, commit that as the release record.

## Rollback (decide fast, verify after)

Trigger: smoke FAIL, health version wrong, gateway 5xx, or buyers
report breakage. Additive changes should not break clients; if they
do, treat it as an incident, not a debate.

1. Render Dashboard → service → **Deploys** → previous successful
   deploy → **Rollback**. This reuses its build artifact and
   auto-disables autodeploys (so a push can't re-ship the bad build).
   Free plan retains only the two most recent previous deploys —
   another reason step 2 records the commit: older targets need
   **Manual Deploy → Deploy a specific commit**.
2. Rollback does **not** revert env vars or service config, and
   names alone cannot restore values. This release changes no
   config; if a future one does, preserve prior values in the
   owner's password manager before deploying, never in notes.
3. Verify the rollback with a **baseline profile**, not the new
   contract: the pre-1.1.0 service has no `/v1/coverage` and older
   error shapes, so the full smoke script will "fail" a healthy
   rollback. Check `/health` version = recorded known-good, one
   gateway data endpoint (e.g. holidays/check) returns 200, and
   direct origin access is still 403.
4. Revert the RapidAPI listing/OpenAPI to the step-2 snapshot if
   step 6 already happened — listing must never promise endpoints
   the origin no longer serves.
5. Fix forward on a branch; re-enable autodeploys only after the
   gate passes on the fixed tree. Note the incident in the ledger.

## Secret-leak response

If a real key ever lands in Git: **rotate first** (RapidAPI proxy
secret / CWA key), then purge history. Deleting the line is not a
fix — leaked keys stay valid for years. The gate's secret scan
exists so this page stays hypothetical.
