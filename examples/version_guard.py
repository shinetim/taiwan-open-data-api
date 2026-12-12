"""Version guard for the Taiwan Open Data API (Batch AL).

Pure functions, no network, no quota. Copy this file; pin the copy you
ship. Guide: ../docs/versioning-and-deprecation.md

Rules it implements:
- The path major (/v1) is the contract. A different major means
  "read the migration guide", never "keep calling and hope".
- The release version (e.g. 1.2.1, from /v1/coverage) only tells you
  *that* something shipped inside /v1. Additive/Fix releases need no
  code change; use a change as a prompt to re-read the changelog.
- Unknown enum values (data_status etc.) normalise to "unknown":
  log them, never crash, never silently treat them as live/bundled.
"""
from __future__ import annotations

import re

KNOWN_DATA_STATUSES = frozenset({
    "bundled", "official_csv", "weekends_only", "mixed", "live",
    "stale", "demo_fixture_not_live", "live_upstream_configured",
    "unavailable",
})
_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def parse_release(version):
    """'1.2.1' -> (1, 2, 1); anything else -> None (opaque, do not gate)."""
    if not isinstance(version, str):
        return None
    m = _VERSION_RE.match(version.strip())
    return tuple(int(g) for g in m.groups()) if m else None


def classify_release_change(old, new):
    """What a /v1/coverage `version` change means for your code.

    Returns one of: "unchanged", "additive_or_fix" (re-read changelog,
    no code change expected), "major" (migration guide territory),
    "unknown" (unparseable — treat as a prompt to look, not a crash).
    A downgrade is reported as "unknown": it should not happen, and
    silently accepting it would hide a rollback you may care about.
    """
    o, n = parse_release(old), parse_release(new)
    if o is None or n is None:
        return "unchanged" if old == new else "unknown"
    if o == n:
        return "unchanged"
    if n < o:
        return "unknown"
    if n[0] != o[0]:
        return "major"
    return "additive_or_fix"


def path_major(path):
    """'/v1/holidays/check' -> 1; '/health' or junk -> None."""
    if not isinstance(path, str):
        return None
    m = re.match(r"^/v(\d+)(?:/|$)", path)
    return int(m.group(1)) if m else None


def check_path(path, expected_major=1):
    """True if `path` is on the major you coded against.

    /health is unversioned by design and returns True.
    """
    if path == "/health":
        return True
    return path_major(path) == expected_major


def normalise_data_status(value):
    """Known status unchanged; anything else -> 'unknown' (log it)."""
    return value if isinstance(value,str) and value in KNOWN_DATA_STATUSES else "unknown"


if __name__ == "__main__":  # tiny self-demo, no network
    print(classify_release_change("1.2.1", "1.3.0"))   # additive_or_fix
    print(classify_release_change("1.2.1", "2.0.0"))   # major
    print(normalise_data_status("some_future_status"))  # unknown
