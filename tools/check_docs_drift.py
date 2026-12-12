#!/usr/bin/env python3
"""Docs-drift guard (Batch AW): every buyer-facing surface must agree
with the code, or this exits 1 naming the surface and the mismatch.

Canonical truth: app.main ROUTES / ENDPOINT_ERRORS / ERROR_CONTRACT /
API_VERSION, plus openapi.json for parameter names+requiredness (the
manifest is generated from those; build_manifest.py --check covers
manifest/OpenAPI regeneration, this guard covers everything else a
buyer actually copies from).

Surfaces checked: api-manifest.json, openapi.json, SDKs (py+js),
Postman, Insomnia, Bruno, listing-copy.md endpoint table + error list,
docs/quickstart.md + docs/caching.md (must name all endpoints),
every /v1/... mention and "NNN code" pair in docs/README/examples,
structured_log.py endpoint allowlist, version stamps, and hard-coded
test-count claims in README (they rot; do not write them).

Usage: python3 tools/check_docs_drift.py   (exit 0 = no drift)
"""
import glob
import json
import os
import re
import sys

BASE = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, BASE)
os.environ.setdefault("DEMO_MODE", "1")
from app import main  # noqa: E402

PUBLIC = sorted(p for p in main.ROUTES if p != "/health")
VERSION = main.API_VERSION
# /v2 appears only as an honest "not today / future major path" note.
V2_ALLOWED = {"listing-copy.md", "docs/versioning-and-deprecation.md",
              "docs/CHANGELOG.md", "docs/quickstart.md",
              "docs/public-changelog.md", "docs/status-and-support.md"}

problems = []


def drift(surface, msg):
    problems.append(f"{surface}: {msg}")


def read(rel):
    with open(os.path.join(BASE, rel), encoding="utf-8") as fh:
        return fh.read()


def check_paths(surface, found):
    if sorted(found) != PUBLIC:
        drift(surface, f"paths {sorted(found)} != routes {PUBLIC}")


def check_params(surface, path, found, canonical, required_enabled=None):
    """found: {name: enabled_bool}; canonical: {name: required_bool}."""
    if set(found) != set(canonical):
        drift(surface, f"{path} params {sorted(found)} != {sorted(canonical)}")
        return
    for name, required in canonical.items():
        if required and not found[name]:
            drift(surface, f"{path} required param {name!r} is disabled/absent")


def check_errors(surface, path, found_statuses):
    want = main.ENDPOINT_ERRORS[path]
    if sorted(found_statuses) != want:
        drift(surface, f"{path} errors {sorted(found_statuses)} != {want}")


def parse_error_line(surface, path, text):
    m = re.search(r"Errors[^:]*: ([^.]*)\.", text or "")
    if not m:
        drift(surface, f"{path} has no Errors line")
        return
    pairs = re.findall(r"(\d{3}) ([a-z_]+)", m.group(1))
    check_errors(surface, path, [int(s) for s, _ in pairs])
    for status, code in pairs:
        if main.ERROR_CONTRACT[int(status)]["code"] != code:
            drift(surface, f"{path} {status} labelled {code!r}")


# --- canonical parameters from OpenAPI (explicit requiredness) -------
spec = json.loads(read("openapi.json"))
PARAMS = {}
check_paths("openapi.json", spec["paths"])
if spec["info"]["version"] != VERSION:
    drift("openapi.json", f"version {spec['info']['version']} != {VERSION}")
for path in PUBLIC:
    if set(spec["paths"].get(path, {})) != {"get"}:
        drift("openapi.json", f"{path} methods != [get]")
    op = spec["paths"].get(path, {}).get("get", {})
    params = {}
    for p in op.get("parameters", []):
        if "required" not in p:
            drift("openapi.json",
                  f"{path} param {p['name']!r} omits explicit 'required'")
        params[p["name"]] = bool(p.get("required"))
    PARAMS[path] = params
    responses = op.get("responses", {})
    check_errors("openapi.json", path,
                 [int(s) for s in responses if s != "200"])
    for status, resp in responses.items():
        if status == "200":
            continue
        code = main.ERROR_CONTRACT[int(status)]["code"]
        if not resp.get("description", "").startswith(code + " —"):
            drift("openapi.json", f"{path} {status} description lacks {code!r}")

# --- manifest ---------------------------------------------------------
manifest = json.loads(read("api-manifest.json"))
if manifest["version"] != VERSION:
    drift("api-manifest.json", f"version {manifest['version']} != {VERSION}")
check_paths("api-manifest.json", [e["path"] for e in manifest["endpoints"]])
for e in manifest["endpoints"]:
    check_params("api-manifest.json", e["path"],
                 {p["name"]: True for p in e["parameters"]}, PARAMS[e["path"]])
    for p in e["parameters"]:
        if p["required"] != PARAMS[e["path"]][p["name"]]:
            drift("api-manifest.json",
                  f"{e['path']} param {p['name']!r} required={p['required']}")
    check_errors("api-manifest.json", e["path"], e["error_statuses"])
    want_codes = [main.ERROR_CONTRACT[s]["code"] for s in e["error_statuses"]]
    if e["error_codes"] != want_codes:
        drift("api-manifest.json", f"{e['path']} error_codes {e['error_codes']}")
if set(manifest["error_contract"]) != {str(s) for s in main.ERROR_CONTRACT}:
    drift("api-manifest.json", "error_contract keys != contract statuses")
if manifest.get("global_error_statuses") != [404, 405, 500]:
    drift("api-manifest.json", "global_error_statuses != [404, 405, 500]")
for status, entry in manifest["error_contract"].items():
    if status.isdigit() and int(status) in main.ERROR_CONTRACT \
            and entry != main.ERROR_CONTRACT[int(status)]:
        drift("api-manifest.json", f"error_contract[{status}] differs")

# --- SDKs: TTL table + call sites must cover exactly the routes ------
def check_sdk(surface, text, call_re, key_re, ttl_name):
    block = re.search(ttl_name + r"\s*=\s*\{(.*?)\n\}", text, re.S)
    ttl = re.findall(r'"(/v1/[^"]+)"', block.group(1)) if block else []
    check_paths(surface + " " + ttl_name, ttl)
    calls = {}
    for path, body in re.findall(call_re, text, re.S):
        if path in calls:
            drift(surface, f"duplicate call site for {path}")
        calls[path] = {k: True for k in re.findall(key_re, body)}
    check_paths(surface + " call sites", calls)
    for path in PUBLIC:
        if path in calls:
            check_params(surface, path, calls[path], PARAMS[path])


check_sdk("examples/sdk/taiwan_open_data.py",
          read("examples/sdk/taiwan_open_data.py"),
          r'_get\("(/v1/[^"]+)"(?:,\s*\{([^}]*)\})?', r'"([a-z]+)":', "_TTL")
check_sdk("examples/sdk/taiwan-open-data.mjs",
          read("examples/sdk/taiwan-open-data.mjs"),
          r'get\("(/v1/[^"]+)"(?:,\s*\{([^}]*)\})?', r'(?:^|[{,])\s*([a-z]+)(?=\s*[:,}]|\s*$)', "TTL_MS")

# --- Postman ----------------------------------------------------------
pm = json.loads(read("examples/postman/taiwan-open-data.postman_collection.json"))
if pm["info"].get("version") != VERSION or VERSION not in pm["info"]["name"]:
    drift("postman", "collection name/version stamp != " + VERSION)


def walk(items):
    for item in items:
        yield from walk(item["item"]) if "item" in item else [item]


pm_paths = []
for item in walk(pm["item"]):
    if item["request"].get("method") != "GET":
        drift("postman", f"{item['name']} method != GET")
    url = item["request"]["url"]
    path = "/" + url["raw"].split("}}/")[-1].split("?")[0]
    pm_paths.append(path)
    if path in PARAMS:
        check_params("postman", path,
                     {q["key"]: not q.get("disabled")
                      for q in url.get("query", [])}, PARAMS[path])
        parse_error_line("postman", path, item["request"].get("description", ""))
check_paths("postman", pm_paths)

# --- Insomnia ---------------------------------------------------------
ins = json.loads(read("examples/insomnia/taiwan-open-data.insomnia.json"))
ins_paths = []
for r in ins["resources"]:
    if r["_type"] == "workspace" and VERSION not in r["name"]:
        drift("insomnia", "workspace name lacks version " + VERSION)
    if r["_type"] != "request":
        continue
    if r.get("method") != "GET":
        drift("insomnia", f"{r['name']} method != GET")
    path = "/" + r["url"].split("}}/")[-1].split("?")[0]
    ins_paths.append(path)
    if path in PARAMS:
        check_params("insomnia", path,
                     {p["name"]: not p.get("disabled")
                      for p in r.get("parameters", [])}, PARAMS[path])
        parse_error_line("insomnia", path, r.get("description", ""))
check_paths("insomnia", ins_paths)

# --- Bruno ------------------------------------------------------------
bruno = json.loads(read("examples/bruno/taiwan-open-data/bruno.json"))
if VERSION not in bruno["name"]:
    drift("bruno", "collection name lacks version " + VERSION)
bru_paths = []
for rel in glob.glob("examples/bruno/taiwan-open-data/*/*.bru", root_dir=BASE):
    text = read(rel)
    m = re.search(r"url: \{\{baseUrl\}\}(/v1/\S+)", text)
    if not m:
        continue  # folder.bru
    path = m.group(1)
    if not re.search(r"^get \{", text, re.M):
        drift("bruno " + rel, "request block is not GET")
    bru_paths.append(path)
    block = re.search(r"params:query \{(.*?)\}", text, re.S)
    found = {}
    if block:
        for line in block.group(1).strip().splitlines():
            name = line.strip().split(":")[0]
            found[name.lstrip("~")] = not name.startswith("~")
    if path in PARAMS:
        check_params("bruno " + rel, path, found, PARAMS[path])
        parse_error_line("bruno " + rel, path, text)
check_paths("bruno", bru_paths)

# --- listing: endpoint table + error list + version example ----------
listing = read("listing-copy.md")
table = re.findall(r"^\| GET (/v1/\S+?) \| ([^|]+) \|", listing, re.M)
check_paths("listing-copy.md endpoint table", [p for p, _ in table])
for path, cell in table:
    if path not in PARAMS:
        continue
    found = {}
    for token in cell.replace("`", "").split(","):
        token = token.strip()
        if token in ("—", "-", ""):
            continue
        optional = token.endswith("?")
        found[token.rstrip("?")] = True
        if optional == PARAMS[path].get(token.rstrip("?"), False):
            drift("listing-copy.md",
                  f"{path} param {token!r} optional marker wrong")
    check_params("listing-copy.md", path, found, PARAMS[path])
faq_errors = re.findall(r"(\d{3}) ([a-z_]+)(?: ·|\))", listing)
if {int(s): c for s, c in faq_errors} != {
        s: e["code"] for s, e in main.ERROR_CONTRACT.items()}:
    drift("listing-copy.md", f"FAQ error list {faq_errors} != contract")

# --- prose surfaces: no phantom paths, no wrong status/code pairs ----
prose = (["README.md", "listing-copy.md"] + sorted(glob.glob("docs/*.md", root_dir=BASE))
         + sorted(glob.glob("examples/**/*.md", root_dir=BASE, recursive=True))
         + sorted(glob.glob("examples/*.py", root_dir=BASE))
         + sorted(glob.glob("examples/cookbook/*.py", root_dir=BASE))
         + sorted(glob.glob("examples/cookbook/*.mjs", root_dir=BASE)))
for rel in prose:
    text = read(rel)
    for ver in re.findall(r'"version":\s*"([\d.]+)"', text):
        if ver != VERSION:
            drift(rel, f'version example {ver} != {VERSION}')
    for path in set(re.findall(r"/v\d+/[a-z][a-z/-]*(?![a-z0-9/-])", text)):
        path = path.rstrip("-/")
        if path.startswith("/v2"):
            if rel not in V2_ALLOWED:
                drift(rel, f"mentions {path} (no /v2 exists)")
        elif not path.startswith("/v1/"):
            drift(rel, f"mentions {path} (no such major version)")
        elif path not in PUBLIC:
            drift(rel, f"mentions unknown path {path}")
    for status, code in re.findall(r"\b(400|403|404|405|500|502|503) ([a-z]+_[a-z_]+)\b", text):
        if main.ERROR_CONTRACT[int(status)]["code"] != code:
            drift(rel, f"{status} labelled {code!r}")
for rel in ("docs/quickstart.md", "docs/caching.md"):
    mentioned = {p.rstrip("-/") for p in re.findall(r"/v1/[a-z][a-z/-]*", read(rel))}
    if mentioned != set(PUBLIC):
        drift(rel, f"names {sorted(mentioned)}, must name all endpoints")
for rel in ("docs/quickstart.md", "docs/versioning-and-deprecation.md",
            "listing-copy.md"):
    if VERSION not in read(rel):
        drift(rel, "does not stamp current version " + VERSION)
changelog = read("docs/CHANGELOG.md")
top = re.search(r"^## \[([\d.]+)\]", changelog, re.M)
if not top or top.group(1) != VERSION:
    drift("docs/CHANGELOG.md", "newest entry is not " + VERSION)
if re.search(r"\b\d+ tests\b", read("README.md")):
    drift("README.md", "hard-coded test count (rots; remove the number)")

# --- Batch BY additive feature fields ---------------------------------
# A new response field that only the code knows about is invisible to
# buyers; one that only the docs promise is a lie. Pin both directions
# for feature fields buyers are told to branch/render on.
FEATURE_FIELDS = {"/v1/workdays/add": ["days_off_skipped",
                                       "holidays_skipped"]}
for path, fields in FEATURE_FIELDS.items():
    schema = (spec["paths"][path]["get"]["responses"]["200"]
              ["content"]["application/json"]["schema"])
    for field in fields:
        if field not in schema.get("properties", {}):
            drift("openapi.json", f"{path} 200 schema lacks {field!r}")
        if field not in schema.get("required", []):
            drift("openapi.json", f"{path} 200 schema {field!r} not required")
        for rel in ("docs/quickstart.md", "docs/CHANGELOG.md",
                    "README.md"):
            if field not in read(rel):
                drift(rel, f"does not document {path} field {field!r}")
        # Listing: the endpoint's own table row must name the field
        # (a mention elsewhere does not help a buyer scanning the table).
        row = re.search(r"^\| GET " + re.escape(path) + r" \|.*$",
                        listing, re.M)
        if not row or field not in row.group(0):
            drift("listing-copy.md",
                  f"{path} table row does not document {field!r}")

# --- Batch CK cookbook -------------------------------------------------
# Recipes buyers copy must exist, be named in the cookbook page with
# their quota cost, handle the typed error, and keep the honest FX
# caveat. (Execution vs local demo is tests/test_cookbook.py.)
COOKBOOK = ["delivery_promise.py", "delivery-promise.mjs",
            "fx_invoice_snapshot.py", "fx-invoice-snapshot.mjs",
            "weather_scheduling.py", "weather-scheduling.mjs",
            "holiday_calendar_sync.py", "holiday-calendar-sync.mjs",
            "quota_budgeting.py", "quota-budgeting.mjs"]
cook_doc = read("docs/cookbook.md")
for name in COOKBOOK:
    rel = "examples/cookbook/" + name
    try:
        text = read(rel)
    except OSError:
        drift(rel, "cookbook recipe missing")
        continue
    if name not in cook_doc:
        drift("docs/cookbook.md", f"does not name recipe {name}")
    if "quota_cost" not in text and "Quota cost" not in text:
        drift(rel, "does not state its quota cost")
    if "TaiwanOpenDataError" not in text:
        drift(rel, "does not handle the typed SDK error")
for rel in ("docs/cookbook.md", "examples/cookbook/fx_invoice_snapshot.py",
            "examples/cookbook/fx-invoice-snapshot.mjs"):
    if "Bank of Taiwan" not in read(rel):
        drift(rel, "FX recipe lost its Bank of Taiwan filing caveat")
for rel in ("examples/cookbook/delivery_promise.py",
            "examples/cookbook/delivery-promise.mjs"):
    if "holidays_skipped" not in read(rel):
        drift(rel, "delivery recipe does not explain skipped holidays")


# --- Batch CQ trust/status pack ---------------------------------------
# Public changelog must stay honest (undeployed marked, version stamped,
# 30-day promise), status doc must keep every communication template and
# the support boundaries, and no surface may reintroduce a reply-time /
# uptime promise (BF claims register).
try:
    pub = read("docs/public-changelog.md")
except OSError:
    pub = ""
    drift("docs/public-changelog.md", "missing")
for token in ("NOT yet", "not yet deployed", "at least 30 days",
              "no SLA", "No endpoint is currently deprecated",
              "docs/CHANGELOG.md", VERSION):
    if token not in pub:
        drift("docs/public-changelog.md", f"lost trust token {token!r}")
status = read("docs/status-and-support.md")
for token in ("Degraded upstream", "Stale data being served",
              "Quota / rate-limit confusion", "Breaking-change",
              "Resolved", "Support boundaries", "never ask for your API key",
              "no reply-time", "next update"):
    if token.lower() not in status.lower():
        drift("docs/status-and-support.md", f"lost template/boundary {token!r}")
for rel in prose:
    text = read(rel)
    if re.search(r"within \d+ business days", text, re.I):
        drift(rel, "reply-time promise (BF: none anywhere)")
    if re.search(r"99\.\d+\s*%\s*uptime", text, re.I):
        drift(rel, "uptime percentage claim (none measured)")

# --- structured-log endpoint allowlist --------------------------------
log_text = read("examples/structured_log.py")
block = re.search(r"ENDPOINTS = frozenset\(\{(.*?)\}\)", log_text, re.S)
allow = set(re.findall(r'"([^"]+)"', block.group(1))) if block else set()
if allow != set(PUBLIC) | {"/health"}:
    drift("examples/structured_log.py", f"ENDPOINTS {sorted(allow)} != routes+health")
block = re.search(r"CODES = frozenset\(\{(.*?)\}\)", log_text, re.S)
codes = set(re.findall(r'"([a-z_]+)"', block.group(1))) if block else set()
origin = {e["code"] for e in main.ERROR_CONTRACT.values()}
if not origin <= codes:
    drift("examples/structured_log.py", f"CODES missing {sorted(origin - codes)}")

if problems:
    print(f"DOCS DRIFT ({len(problems)}):")
    for p in problems:
        print(" -", p)
    sys.exit(1)
print(f"no docs drift: {len(PUBLIC)} endpoints, version {VERSION}, "
      "manifest/OpenAPI/SDKs/Postman/Insomnia/Bruno/listing/docs agree")
