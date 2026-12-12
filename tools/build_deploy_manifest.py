#!/usr/bin/env python3
"""Batch BM: deploy bundle manifest -- the exact commit-ready file list.

    python3 tools/build_deploy_manifest.py           # write deploy-manifest.json
    python3 tools/build_deploy_manifest.py --check   # fail if disk != manifest

The manifest pins every commit-ready file by size + sha256, names what
is excluded and why, and records the release baseline honestly: the
deployed service is the auth/FX fix only (provisional, batch BL);
1.1.0/1.2.0/1.2.1 are local and UNRELEASED until the parent deploys.
``taiwan-open-data-api.zip`` is a stale Dec-10 bundle, kept only as a
diff baseline -- never deploy from it. The manifest excludes itself
(a file cannot pin its own hash); the gate checks everything else.
Env var NAMES are listed; values never appear here.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import sys
import zipfile

BASE = pathlib.Path(__file__).resolve().parent.parent
OUT = BASE / "deploy-manifest.json"
EXCLUDED = {
    "taiwan-open-data-api.zip": "stale Dec-10 bundle; deploy from source",
    "hosting-owner-steps-kill.md": "internal owner notes, not repo content",
    "deploy-manifest.json": "commit it too; excluded only from its own hash list",
}
ENV_VARS = ["RAPIDAPI_PROXY_SECRET", "CWA_API_KEY", "HOLIDAY_CSV_URL",
            "PORT"]  # names only; values live in Render, never in repo


def commit_ready() -> list[pathlib.Path]:
    files = []
    for path in sorted(BASE.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(BASE).as_posix()
        if "__pycache__" in path.parts or ".git" in path.parts \
                or path.suffix in (".pyc", ".zip", ".pem", ".key", ".p12") \
                or (path.name.startswith(".env")
                    and path.name != ".env.sample") \
                or path.name.startswith("credentials"):
            continue
        if rel in EXCLUDED:
            continue
        files.append(path)
    return files


def build() -> dict:
    entries = []
    for path in commit_ready():
        data = path.read_bytes()
        entries.append({
            "path": path.relative_to(BASE).as_posix(),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
    stale = BASE / "taiwan-open-data-api.zip"
    changed, new = [], [e["path"] for e in entries]
    if stale.exists():
        with zipfile.ZipFile(stale) as zf:
            zipped = {n: zf.read(n) for n in zf.namelist()
                      if not n.endswith("/")}
        changed = sorted(
            e["path"] for e in entries if e["path"] in zipped
            and hashlib.sha256(zipped[e["path"]]).hexdigest() != e["sha256"])
        new = sorted(e["path"] for e in entries if e["path"] not in zipped)
    version = json.loads((BASE / "openapi.json").read_text())["info"]["version"]
    return {
        "service": "taiwan-open-data-api",
        "version": version,
        "baseline": {
            "deployed_provisional": "auth/exchange-rate fix + direct-access "
            "blocking on the initial surface (batch BL; verify /health "
            "live before quoting)",
            "local_unreleased": ["1.1.0 coverage", "1.2.0 error shape",
                                 "1.2.1 attribution/docs"],
            "stale_zip_baseline": "taiwan-open-data-api.zip (Dec 10, "
            "pre-coverage); changed/new lists below are vs that zip, "
            "NOT vs the deployed fix -- no local git history exists to "
            "diff against the deployed commit, so the parent records "
            "the live commit/deploy id at deploy time (docs/RELEASE.md)",
        },
        "changed_vs_stale_zip": changed,
        "new_vs_stale_zip": new,
        "excluded_from_commit": EXCLUDED,
        "env_vars_required_names_only": ENV_VARS,
        "commit_ready_files": entries,
    }


def main() -> int:
    manifest = build()
    if "--check" in sys.argv:
        if not OUT.exists():
            print("MANIFEST FAIL: deploy-manifest.json missing; run "
                  "tools/build_deploy_manifest.py")
            return 1
        on_disk = json.loads(OUT.read_text())
        if on_disk != manifest:
            old = {e["path"]: e["sha256"]
                   for e in on_disk.get("commit_ready_files", [])}
            new = {e["path"]: e["sha256"]
                   for e in manifest["commit_ready_files"]}
            for path in sorted(set(old) | set(new)):
                if old.get(path) != new.get(path):
                    print(f"MANIFEST DRIFT: {path}")
            print("Re-run tools/build_deploy_manifest.py and re-review "
                  "the diff before deploying.")
            return 1
        print(f"MANIFEST PASS: {len(manifest['commit_ready_files'])} "
              f"commit-ready files pinned, version {manifest['version']}")
        return 0
    OUT.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"wrote deploy-manifest.json: "
          f"{len(manifest['commit_ready_files'])} files, "
          f"{len(manifest['changed_vs_stale_zip'])} changed + "
          f"{len(manifest['new_vs_stale_zip'])} new vs stale zip")
    return 0


if __name__ == "__main__":
    sys.exit(main())
