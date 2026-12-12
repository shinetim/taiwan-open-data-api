#!/usr/bin/env python3
"""Canonical API manifest builder/checker (Batch K).

Single source of truth: app.main ROUTES + ERROR_CONTRACT +
ENDPOINT_ERRORS + API_VERSION. Generates api-manifest.json and syncs
openapi.json (version + per-endpoint error responses + Error schema)
from it, so manifest/OpenAPI cannot silently drift from the declared
contract (completeness of ENDPOINT_ERRORS itself is pinned by the
live-HTTP failure tests, not by this generator).

Usage: python3 tools/build_manifest.py [--check]
  --check: exit 1 if manifest/openapi differ from generated (CI/tests).
"""
import json, os, sys
BASE = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, BASE)
os.environ.setdefault("DEMO_MODE", "1")
from app import main  # noqa: E402

def build():
    with open(os.path.join(BASE, "openapi.json"), encoding="utf-8") as fh:
        spec = json.load(fh)
    public = sorted(p for p in main.ROUTES if p != "/health")
    if sorted(spec["paths"]) != public:
        raise SystemExit(f"openapi paths {sorted(spec['paths'])} != routes {public}")
    if sorted(main.ENDPOINT_ERRORS) != public:
        raise SystemExit("ENDPOINT_ERRORS keys != public routes")
    endpoints = []
    for path in public:
        op = spec["paths"][path]["get"]
        errors = main.ENDPOINT_ERRORS[path]
        # sync OpenAPI responses: keep 200, regenerate error entries
        responses = {"200": op["responses"]["200"]}
        for st in errors:
            c = main.ERROR_CONTRACT[st]
            responses[str(st)] = {
                "description": f"{c['code']} — {c['meaning']}",
                "content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/Error"}}}}
        op["responses"] = responses
        # Stable operationId (Batch BM): code generators and RapidAPI
        # Studio otherwise invent names that churn between imports.
        parts = [s for s in path.split("/") if s and s != "v1"]
        op["operationId"] = "get" + "".join(
            s.replace("-", " ").title().replace(" ", "") for s in parts)
        endpoints.append({
            "path": path, "method": "GET", "summary": op.get("summary", ""),
            "parameters": [{"name": p["name"], "required": bool(p.get("required"))}
                           for p in op.get("parameters", [])],
            "error_statuses": errors,
            "error_codes": [main.ERROR_CONTRACT[st]["code"] for st in errors],
        })
    spec["info"]["version"] = main.API_VERSION
    spec.setdefault("components", {}).setdefault("schemas", {})["Error"] = {
        "type": "object",
        "required": ["error", "code", "retryable"],
        "properties": {
            "error": {"type": "string", "description": "Human-readable message; do not branch on it."},
            "code": {"type": "string", "description": "Stable machine-readable code."},
            "retryable": {"type": "boolean", "description": "Safe to retry later unchanged."},
            "data_status": {"type": "string", "enum": ["unavailable"]},
            "endpoints": {"type": "array", "items": {"type": "string"}},
        }}
    manifest = {
        "service": "taiwan-open-data-api", "version": main.API_VERSION,
        "generated_from": "app.main ROUTES/ERROR_CONTRACT/ENDPOINT_ERRORS via tools/build_manifest.py — do not hand-edit",
        "public_health_path": "/health",
        "endpoints": endpoints,
        "error_contract": {str(st): c for st, c in sorted(main.ERROR_CONTRACT.items())},
        "global_error_statuses": [404, 405, 500],
        "notes": [
            "Unknown paths return 403 before gateway auth, 404 after (no route enumeration unauthenticated).",
            "Non-GET methods return 405 JSON (Allow: GET; HEAD only on /health), never an HTML error page.",
            "Branch on HTTP status + code; error message text may improve without notice.",
        ],
    }
    return manifest, spec

def render(obj):
    return json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=False) + "\n"

if __name__ == "__main__":
    manifest, spec = build()
    targets = {"api-manifest.json": manifest, "openapi.json": spec}
    if "--check" in sys.argv:
        bad = []
        for name, obj in targets.items():
            path = os.path.join(BASE, name)
            cur = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
            # openapi may be reformatted; compare parsed, manifest exact
            ok = (cur == render(obj)) if name == "api-manifest.json" else \
                 (json.loads(cur) == obj if cur else False)
            if not ok: bad.append(name)
        if bad:
            print("DRIFT:", ", ".join(bad), "— run tools/build_manifest.py"); sys.exit(1)
        print(f"manifest+openapi in sync: {len(manifest['endpoints'])} endpoints, v{manifest['version']}")
    else:
        for name, obj in targets.items():
            with open(os.path.join(BASE, name), "w", encoding="utf-8") as fh:
                fh.write(render(obj))
        print(f"wrote api-manifest.json + openapi.json: {len(manifest['endpoints'])} endpoints, v{manifest['version']}")
