# Versioning & deprecation — what can change under you, and what cannot

> ⚠️ DEPLOY GATE (internal, do not paste): this document describes the
> prepared v1.2.1 build incl. `/v1/coverage`; the deployed API has
> seven data endpoints until deploy. Do not publish/share as subscriber
> docs before deployment + smoke tests confirm all ten data endpoints
> are callable with a subscriber key; remove this banner only then.

The short version: **pin to `/v1`, read fields tolerantly, and watch
`docs/CHANGELOG.md`.** Nothing in `/v1` is silently redefined. A breaking
change ships only under a new major path (`/v2/...`), announced at least
30 days before it takes effect. No endpoint is currently deprecated, and
there is no `/v2` today.

## Three different "versions" — do not confuse them

| Version | Example | What it means | When it moves |
|---|---|---|---|
| Path major | `/v1/...` | The contract you coded against | Only for a breaking change, as `/v2/...` |
| Release | `1.2.1` in `/v1/coverage` `version`, `api-manifest.json`, OpenAPI `info.version` | Which build of the `/v1` contract is deployed | Additive/Fix releases inside `/v1` |
| Data | `bundled_calendar_version`, `official_csv_revision`, `authoritative_years`, `last_refresh` | Which official dataset / how fresh | Whenever the source data updates — **not** an API change |

A new holiday year appearing in `authoritative_years` is data arriving,
not a version bump. Check `/v1/coverage` daily for data; check the
changelog for contract changes. They answer different questions.

## What counts as breaking here (non-exhaustive, this API's surface)

Breaking — new major path + 30+ days' notice + migration path in the
same changelog entry:

- Removing or renaming an endpoint, parameter, or response field
  (e.g. renaming `is_workday`, dropping `/v1/workdays/add`).
- Changing a field's type or meaning (e.g. `is_holiday` becoming a
  string, `rate` switching from TWD-per-USD to USD-per-TWD).
- Making an optional parameter required, or tightening validation so
  previously accepted input now returns `400`.
- Changing a default you may rely on (e.g. `/v1/weather/forecast`
  defaulting to a city other than Taipei, `/v1/fx/convert` default
  direction), a sort order (holidays/forecast periods are chronological),
  or a status code / error `code` for an existing failure.
- Making an always-present field nullable, or reducing plan quota.

Additive — ships inside `/v1`, existing code keeps working:

- A new endpoint, a new optional parameter with a behaviour-preserving
  default, a new response field, a new response header.
- Relaxing validation (accepting input that used to `400`) — with one
  caution: if you stored that input elsewhere, it can now flow through.

Fix — corrected to match the documented contract. If a fix could break
code that relied on the buggy behaviour, it is announced as Breaking
instead. Error **message text** may improve without notice at any time;
branch on HTTP status + `code` + `retryable`, never on message text.

## The one grey area: new enum values

`data_status` / `cache_status` / error `code` can gain **new values**
inside `/v1` (for example a future `data_status` you have not seen).
That is additive on the wire but breaks a client whose parser rejects
unknown values. So, from day one:

- Treat unknown enum values as `"unknown"` — log them, do not crash,
  and do not silently treat them as `live`/`bundled`.
- Ignore response fields you do not use; never assert an exact field
  set or field order.
- Treat identifiers and version strings as opaque; compare the release
  version only to detect *that* it changed, not to gate behaviour on
  exact patch numbers.

`examples/version_guard.py` is a copy-paste implementation of exactly
these rules (pure functions, no network, no quota): it classifies a
release-version change, flags a major-path change as "read the
migration guide", and normalises unknown `data_status` values safely.

## Deprecation lifecycle (if it is ever needed)

1. **Announce** in `docs/CHANGELOG.md` and the RapidAPI listing, with a
   sunset date at least 30 days out and the migration path in the same
   entry.
2. **Overlap**: the old behaviour keeps working until that date. The
   replacement (under `/v2/...` for a breaking change) is available
   during the overlap so you can migrate and test before the deadline,
   not after it.
3. **Remove** only on/after the published date, only under the new
   major path. `/v1` behaviour is not redefined in place. A published
   sunset date is never shortened after announcement.

Emergency unavailability is not a contract change: if a source dataset
is withdrawn, a licence changes, or a security flaw must be closed, an
endpoint may return `503 service_unavailable` (or labelled stale data
within its bound) while the contract itself stays as documented. That
is announced in the changelog and listing as soon as it is known, with
what is affected and why. It never redefines `/v1` behaviour in place,
and it is never used to smuggle in a voluntary redesign on short
notice — a voluntary breaking change still gets its new major path and
30+ days.

Honest limits, so you do not code against signals that do not exist:
this API does **not** currently emit `Deprecation` / `Sunset` response
headers, has no per-account version pinning, and cannot email you —
RapidAPI owns the subscriber relationship. Until/unless headers ship
(they would be an Additive change, announced in the changelog), the
changelog + listing are the announcement channel. `examples/version_guard.py` run against your daily
`/v1/coverage` call detects *release* changes only — a breaking-change
announcement can appear in the changelog while the deployed release
is still the old version, so check the changelog itself on your own
schedule (e.g. weekly, and before any release you depend on), not
only when `version` moves. Do not write code that waits for a
header that is not documented as emitted.

## What to do today (5 minutes, once)

1. Keep calling `/v1/...`; record the `version` from your daily
   `/v1/coverage` response next to your logs.
2. Make your parser tolerant (unknown fields ignored, unknown enum →
   `"unknown"`, no exact-shape assertions) — or copy
   `examples/version_guard.py`.
3. Subscribe to changes the only way that exists: re-read
   `docs/CHANGELOG.md` on a regular schedule and when `version`
   moves (an announcement precedes the release it describes). Additive/Fix entries need
   no code change unless they say otherwise; a Breaking entry gives
   you 30+ days and the migration path before anything takes effect.
