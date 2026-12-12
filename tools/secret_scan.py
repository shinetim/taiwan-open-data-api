#!/usr/bin/env python3
"""Batch BM: prove no real keys are in the deploy bundle.

Scans every text file in the tree (except __pycache__ and binary
bundles) for high-confidence secret shapes and generic
``name = "value"`` credential assignments. Findings print file:line
and pattern name only -- never the matched value.

A generic-assignment hit is excused only when the value is an obvious
placeholder (YOUR_KEY, example, ...) or its sha256 is in
ALLOWLIST_HASHES below (test canaries that exist precisely to prove
secrets do NOT leak into responses). Any new hit fails the gate and
must be reviewed by a human, not allowlisted reflexively: if it is a
real key, rotate it first -- deleting the line does not un-leak it
from Git history.

Exit 0 = clean, 1 = findings. No network, stdlib only.
"""
from __future__ import annotations

import hashlib
import pathlib
import re
import sys

BASE = pathlib.Path(__file__).resolve().parent.parent

HIGH_CONFIDENCE = [
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("github-fine-grained", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("openai-style-key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("aws-access-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private-key-block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("bearer-token", re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{24,}")),
    ("url-with-password", re.compile(r"://[^/\s:@]+:[^/\s:@]{8,}@")),
]
GENERIC = re.compile(
    r"(?i)(api[_-]?key|proxy[_-]?secret|secret|password|passwd|token)"
    r"\s*[:=]\s*[\"']([^\"']{8,})[\"']")
ENV_STYLE = re.compile(
    r"(?m)^\s*(?:export\s+)?[A-Z][A-Z0-9_]*"
    r"(?:KEY|SECRET|TOKEN|PASSWORD)[A-Z0-9_]*\s*=\s*"
    r"([A-Za-z0-9._\-+/=]{8,})\s*$")
PLACEHOLDER = re.compile(
    r"(?i)your[_-]|example|placeholder|changeme|redacted|xxx|"
    r"not[-_ ]a[-_ ]real|fake|dummy|test[-_ ]?(key|secret|token|value)|"
    r"^\$\{|^<|os\.environ|process\.env")
# sha256 of known test-canary values (tests/test_api.py coverage
# no-leak assertions). Hashes only; the values stay in the tests.
ALLOWLIST_HASHES = {
    "e2c6281b2b9a23cd6643913d36ba8d82734649f92e851dc0fe74265c002625ac",
    "c1f6b6bdc2cb92bc5a2f81050c85f263ed969b5d100aab600f18fae6feafd007",
    "bb310ae75eb4a77421ea0d52b9db9a10d93be149185126cbfdada35d55c970e9",
    "11280b8c428e226385630037e91d64e263ddd9e469f32770771209e09a2ae1d4",
}

SKIP_DIRS = {"__pycache__", ".git"}
SKIP_SUFFIXES = {".zip", ".pyc", ".png", ".jpg", ".pdf", ".xlsx"}


def scan(base: pathlib.Path = BASE) -> list[str]:
    findings = []
    for path in sorted(base.rglob("*")):
        if not path.is_file() or SKIP_DIRS & set(path.parts):
            continue
        if path.suffix.lower() in SKIP_SUFFIXES:
            continue
        rel = path.relative_to(base).as_posix()
        if (path.name.startswith(".env") and path.name != ".env.sample") \
                or path.suffix in (".pem", ".key", ".p12"):
            findings.append(f"{rel} [secret-file-present]")
            continue
        for lineno, line in enumerate(
                path.read_text(errors="ignore").splitlines(), 1):
            for name, pattern in HIGH_CONFIDENCE:
                if pattern.search(line):
                    findings.append(f"{rel}:{lineno} [{name}]")
            for match in list(GENERIC.finditer(line)) + \
                    list(ENV_STYLE.finditer(line)):
                value = match.group(match.lastindex)
                if PLACEHOLDER.search(value):
                    continue
                digest = hashlib.sha256(value.encode()).hexdigest()
                if digest in ALLOWLIST_HASHES:
                    continue
                findings.append(
                    f"{rel}:{lineno} [generic-credential-assignment "
                    f"sha256={digest[:12]}]")
    return findings


def main() -> int:
    findings = scan()
    if findings:
        print("SECRET SCAN FAIL -- review each hit; rotate first if real:")
        for finding in findings:
            print(" ", finding)
        return 1
    print("SECRET SCAN PASS: no keys/tokens/private-keys in tree "
          "(placeholders + hashed test canaries only)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
