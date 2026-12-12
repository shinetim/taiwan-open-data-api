#!/usr/bin/env python3
"""Batch BM: one-command pre-deploy gate. Run before every push/deploy:

    python3 tools/predeploy_gate.py

Steps (all must pass; first failure stops with a clear message):
  1. secret scan      -- no real keys in the tree (tools/secret_scan.py)
  2. packaging        -- .gitignore/.dockerignore cover secrets, caches,
                         stale zips, internal notes; no zip/pycache in
                         the commit-ready list
  3. deploy manifest  -- every commit-ready file matches its pinned
                         sha256 (tools/build_deploy_manifest.py --check)
  4. OpenAPI lint     -- version == app API_VERSION, 10 GET-only paths,
                         unique operationIds, explicit `required`,
                         200 + error responses, local $refs resolve,
                         no credential-looking server URL
  5. docs-drift guard -- routes/OpenAPI/manifest/SDKs/collections/
                         listing/docs agree (tools/check_docs_drift.py)
  6. manifest sync    -- api-manifest.json generated from code
                         (tools/build_manifest.py --check)
  7. full test suite  -- python3 -m unittest discover -s tests

Stdlib only, no network. Exit 0 = safe to hand to the deployer.
"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys

BASE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "tools"))


def step(name: str, ok: bool, detail: str = "") -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail else ""))
    return ok


def run(*args: str) -> tuple[bool, str]:
    proc = subprocess.run([sys.executable, *args], cwd=BASE,
                          capture_output=True, text=True)
    tail = (proc.stdout + proc.stderr).strip().splitlines()
    return proc.returncode == 0, tail[-1] if tail else ""


def packaging() -> tuple[bool, str]:
    problems = []
    gitignore = (BASE / ".gitignore").read_text() if (BASE / ".gitignore").exists() else ""
    for needle in (".env", "__pycache__", "*.zip", "hosting-owner-steps-kill.md"):
        if needle not in gitignore:
            problems.append(f".gitignore missing {needle}")
    if not (BASE / ".dockerignore").exists():
        problems.append(".dockerignore missing")
    import build_deploy_manifest as bdm
    for path in bdm.commit_ready():
        if path.suffix in (".zip", ".pyc") or "__pycache__" in path.parts:
            problems.append(f"artifact in commit list: {path.name}")
    return not problems, "; ".join(problems) or "ignore files + commit list clean"


def openapi_lint() -> tuple[bool, str]:
    spec = json.loads((BASE / "openapi.json").read_text())
    problems = []
    if not str(spec.get("openapi", "")).startswith("3."):
        problems.append("openapi field is not 3.x")
    main_py = (BASE / "app" / "main.py").read_text()
    version = re.search(r'API_VERSION = "([^"]+)"', main_py).group(1)
    if spec["info"]["version"] != version:
        problems.append(f"info.version {spec['info']['version']} != {version}")
    paths = spec.get("paths", {})
    if len(paths) != 10:
        problems.append(f"{len(paths)} paths, expected 10")
    op_ids = []
    for path, ops in paths.items():
        if set(ops) != {"get"}:
            problems.append(f"{path}: methods {sorted(ops)}, GET only")
            continue
        op = ops["get"]
        op_ids.append(op.get("operationId"))
        if "200" not in op.get("responses", {}):
            problems.append(f"{path}: no 200 response")
        if not any(code in op.get("responses", {}) for code in ("400", "403")):
            problems.append(f"{path}: no documented error response")
        for param in op.get("parameters", []):
            if "required" not in param:
                problems.append(f"{path}: param {param.get('name')} "
                                "missing explicit required")
    if len(set(op_ids)) != len(op_ids) or None in op_ids:
        problems.append("operationIds missing or duplicated")
    for server in spec.get("servers", []):
        if re.search(r"(?i)key|secret|token", server.get("url", "")):
            problems.append("server URL looks credential-bearing")
    refs = re.findall(r'"\$ref": "#/([^"]+)"',
                      (BASE / "openapi.json").read_text())
    for ref in refs:
        node = spec
        for part in ref.split("/"):
            node = node.get(part.replace("~1", "/"), {}) if isinstance(node, dict) else {}
        if not node:
            problems.append(f"unresolved $ref #/{ref}")
    return not problems, "; ".join(problems) or \
        f"v{version}, 10 GET paths, refs resolve"


def main() -> int:
    import secret_scan
    findings = secret_scan.scan()
    if not step("1 secret scan", not findings,
                "; ".join(findings) or "no keys in tree"):
        return 1
    ok, detail = packaging()
    if not step("2 packaging", ok, detail):
        return 1
    ok, detail = run("tools/build_deploy_manifest.py", "--check")
    if not step("3 deploy manifest", ok, detail):
        return 1
    ok, detail = openapi_lint()
    if not step("4 OpenAPI lint", ok, detail):
        return 1
    ok, detail = run("tools/check_docs_drift.py")
    if not step("5 docs-drift guard", ok, detail):
        return 1
    ok, detail = run("tools/build_manifest.py", "--check")
    if not step("6 api-manifest sync", ok, detail):
        return 1
    ok, detail = run("-m", "unittest", "discover", "-s", "tests")
    if not step("7 full test suite", ok, detail):
        return 1
    print("\nPRE-DEPLOY GATE: PASS -- safe to deploy this exact tree "
          "(docs/RELEASE.md for sequence + rollback).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
