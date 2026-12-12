#!/usr/bin/env python3
"""Polling change detector for the Taiwan Open Data English API.

This API has no webhooks (see docs/webhooks-and-polling.md), so a
poller that wants "tell me when it changed" must diff snapshots
itself. The trap: `fetched_at` / `cache_status` / `last_refresh`
change on every refresh even when the data is identical, so a raw
comparison reports a "change" on every poll. This module strips
exactly those volatile fields (recursively), keeps `data_status`
(live -> stale IS a real change), and hashes the rest canonically.

    detector = ChangeDetector()
    if detector.changed(api.weather_forecast("Taipei")):
        notify_downstream()   # your own webhook, if you want push

Also included: monthly quota estimate for an interval, and a
jittered backoff delay for failed polls. Pure functions, no network,
no key. Offline tests: tests/test_polling_guide.py.
"""
import hashlib
import json
import random

# Fields that move without the data moving. data_status is NOT here:
# live/stale/demo transitions must register as changes.
VOLATILE_KEYS = frozenset({"fetched_at", "cache_status", "last_refresh"})


def canonical(payload):
    """Payload with volatile freshness fields removed, recursively."""
    if isinstance(payload, dict):
        return {k: canonical(v) for k, v in payload.items()
                if k not in VOLATILE_KEYS}
    if isinstance(payload, list):
        return [canonical(v) for v in payload]
    return payload


def fingerprint(payload):
    """Stable hash of the canonical payload (key order irrelevant)."""
    text = json.dumps(canonical(payload), sort_keys=True,
                      ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ChangeDetector:
    """Remembers the last fingerprint; first sighting counts as changed."""

    def __init__(self):
        self._last = None

    def changed(self, payload):
        fp = fingerprint(payload)
        if fp == self._last:
            return False
        self._last = fp
        return True


def monthly_requests(interval_seconds, pollers=1, days=30):
    """Quota estimate: one poller at 30 min is ~1,440/month."""
    if interval_seconds <= 0 or pollers < 1:
        raise ValueError("interval_seconds > 0 and pollers >= 1 required")
    return round(days * 86400 / interval_seconds) * pollers


def next_delay(base_seconds, failures=0, rng=None):
    """Jittered delay: base interval, doubling per consecutive failure
    (capped at 4x), plus up to +10% jitter so pollers that failed
    together do not retry together. Never returns less than base."""
    if base_seconds <= 0 or failures < 0:
        raise ValueError("base_seconds > 0 and failures >= 0 required")
    rng = rng or random
    scaled = base_seconds * min(2 ** failures, 4)
    return scaled + rng.uniform(0, 0.1 * scaled)
