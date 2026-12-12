#!/usr/bin/env python3
"""Batch Z: generate the Postman collection + environment template from
api-manifest.json + openapi.json (single source of truth — do not hand-edit
the outputs; rerun this script).

Complaints solved by construction:
- Shared collections leak keys: the key exists ONLY as the {{rapidApiKey}}
  reference; both files ship it empty, the environment marks it type=secret,
  and the README says Current value only, never Initial/shared/exported.
- Runner burns quota: collection description + every folder says run one
  request at a time; running all ten costs ten requests on your plan.
- Examples drift from the API: requests, params, examples and error lists
  are generated from the manifest/OpenAPI and parity-tested offline.
- 'It just failed': each request carries a test script that names the
  error contract (status + code + retryable) instead of a bare failure,
  and checks attribution on success. Tests never retry or send anything.
"""
import json
import os
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "examples", "postman")
BASE = "https://taiwan-open-data-english-api.p.rapidapi.com"

# Job-first order (coverage first, as the quickstart teaches), grouped.
FOLDERS = [
    ("0 · Start here", ["/v1/coverage"],
     "Run coverage first, once a day, and cache it. It tells you which "
     "holiday years are authoritative before a batch discovers a gap."),
    ("1 · Holidays & workdays",
     ["/v1/holidays/check", "/v1/holidays", "/v1/holidays/next",
      "/v1/workdays/count", "/v1/workdays/add"],
     "Official DGPA calendar. Unknown future years are flagged, never guessed."),
    ("2 · Weather", ["/v1/weather/cities", "/v1/weather/forecast"],
     "CWA 36-hour forecast, English city names; description text stays Chinese."),
    ("3 · USD/TWD", ["/v1/fx/usd-twd", "/v1/fx/convert"],
     "CBC daily closing rate. Check data_status/fetched_at for freshness."),
]
NAMES = {
    "/v1/coverage": "Check coverage first",
    "/v1/holidays/check": "Is this date a workday?",
    "/v1/holidays": "List holidays for a year",
    "/v1/holidays/next": "Next holiday after a date",
    "/v1/workdays/count": "Count workdays in a range",
    "/v1/workdays/add": "Add N workdays to a date",
    "/v1/weather/cities": "List supported cities",
    "/v1/weather/forecast": "36-hour forecast by city",
    "/v1/fx/usd-twd": "Daily USD/TWD closing rate",
    "/v1/fx/convert": "Convert USD <-> TWD",
}
# Optional params whose example is the useful default stay enabled;
# the rest ship disabled so the request means what it says.
# year/from ship DISABLED (sol Batch Z): omitted means current year/today,
# which never ages into an empty-looking demo; enable to pin a value.
ENABLED_OPTIONAL = {("/v1/weather/forecast", "city"),
                    ("/v1/fx/convert", "from"), ("/v1/fx/convert", "to"),
                    ("/v1/workdays/add", "days")}

TEST_SCRIPT = """// Batch Z: name the failure instead of a bare red test. Sends nothing.
const body = (() => { try { return pm.response.json(); } catch (e) { return null; } })();
pm.test("response is JSON", () => pm.expect(body, "non-JSON body").to.be.an("object"));
// Normal examples must SUCCEED: a well-shaped error is still a failure
// here, otherwise all ten endpoints could be down with green tests.
pm.test("example succeeds (HTTP 200)", () =>
  pm.expect(pm.response.code, "status").to.eql(200));
if (pm.response.code === 200) {
  pm.test("200 carries attribution", () =>
    pm.expect(body.attribution, "attribution").to.be.a("string").and.not.empty);
} else if (body && typeof body.code === "string" && typeof body.retryable === "boolean") {
  console.log("Application error", pm.response.code, body.code,
    "retryable=" + body.retryable,
    "— branch on code, do not auto-retry; see docs/quickstart.md Errors.");
} else {
  console.log("Non-application error (likely RapidAPI gateway/auth/quota):",
    pm.response.code, "— check key, plan and gateway URL first.");
}"""

PREREQUEST = """// Quota guard: refuse to send a request that cannot succeed.
// An empty key would still reach the gateway and can count on your plan.
const key = pm.variables.get("rapidApiKey");
if (!key || !String(key).trim()) {
  console.error("rapidApiKey is empty — set it as the environment Current " +
    "value only (secret type, never Initial/shared). See examples/postman/README.md.");
  if (pm.execution && typeof pm.execution.skipRequest === "function") {
    pm.execution.skipRequest();
  } else {
    throw new Error("rapidApiKey is empty; request not sent by this guard " +
      "where the client honours it — verify in your Postman version.");
  }
}"""


def build():
    manifest = json.load(open(os.path.join(ROOT, "api-manifest.json")))
    openapi = json.load(open(os.path.join(ROOT, "openapi.json")))
    by_path = {e["path"]: e for e in manifest["endpoints"]}
    assert manifest["version"] == openapi["info"]["version"]
    ordered = [p for _, paths, _ in FOLDERS for p in paths]
    assert sorted(ordered) == sorted(by_path), "folder map must cover manifest exactly"

    def request_item(path):
        ep, spec = by_path[path], openapi["paths"][path]["get"]
        query = []
        for param in spec.get("parameters", []):
            schema = param.get("schema", {})
            example = schema.get("example")
            if example is None and schema.get("enum"):
                example = "USD" if param["name"] == "from" else "TWD"
            required = bool(param.get("required"))
            enabled = required or (path, param["name"]) in ENABLED_OPTIONAL
            desc = "required" if required else "optional"
            if schema.get("enum"):
                desc += "; one of " + ", ".join(schema["enum"])
            if "minimum" in schema:
                desc += f"; {schema['minimum']}..{schema['maximum']}"
            query.append({"key": param["name"], "value": str(example),
                          "description": desc, "disabled": not enabled})
        raw = "{{baseUrl}}" + path
        enabled_q = [q for q in query if not q["disabled"]]
        if enabled_q:
            raw += "?" + "&".join(f"{q['key']}={q['value']}" for q in enabled_q)
        errors = ", ".join(f"{s} {c}" for s, c in
                           zip(ep["error_statuses"], ep["error_codes"]))
        return {
            "name": f"{NAMES[path]}  ·  GET {path}",
            "event": [
                {"listen": "prerequest", "script": {"type": "text/javascript",
                 "exec": PREREQUEST.split("\n")}},
                {"listen": "test", "script": {"type": "text/javascript",
                 "exec": TEST_SCRIPT.split("\n")}},
            ],
            "request": {
                "method": "GET",
                "header": [{"key": "Accept", "value": "application/json"}],
                "url": {"raw": raw, "host": ["{{baseUrl}}"],
                        "path": path.strip("/").split("/"), "query": query},
                "description": (
                    f"{ep['summary']}.\n\n"
                    "One request = one unit of your RapidAPI quota. "
                    "First call after idle can take ~50 s (cold start): "
                    "set Postman's request timeout to 90 s and retry once "
                    "by hand after a timeout, never in a loop.\n\n"
                    f"Errors this endpoint can return: {errors}. "
                    "Branch on status + code; retryable=true means later, "
                    "not immediately."),
            },
            "response": [],
        }

    collection = {
        "info": {
            "_postman_id": str(uuid.uuid5(uuid.NAMESPACE_URL,
                                          "taiwan-open-data-api/postman")),
            "name": f"Taiwan Open Data API v{manifest['version']} — Holidays, Weather, USD/TWD",
            "description": (
                "Import, set rapidApiKey in the environment's Current value "
                "(secret type; never Initial/shared — shared collections and "
                "exports are how keys leak), then send ONE request at a time: "
                "running the whole collection costs ten requests of your plan "
                "quota. Start with '0 · Start here'. Cold start ~50 s: use a "
                "90 s request timeout. Generated from api-manifest.json + "
                "openapi.json by tools/build_postman.py — do not hand-edit; "
                "full guide: examples/postman/README.md."),
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
            "version": manifest["version"],
        },
        "auth": {"type": "apikey", "apikey": [
            {"key": "key", "value": "X-RapidAPI-Key", "type": "string"},
            {"key": "value", "value": "{{rapidApiKey}}", "type": "string"},
            {"key": "in", "value": "header", "type": "string"},
        ]},
        "variable": [
            {"key": "baseUrl", "value": BASE,
             "description": "RapidAPI gateway (not the origin)."},
            {"key": "rapidApiKey", "value": "",
             "description": "EMPTY on purpose. Set it only as the environment "
                            "Current value (secret). Never type a real key "
                            "into this collection or an Initial/shared value."},
        ],
        "item": [{"name": name, "description": desc,
                  "item": [request_item(p) for p in paths]}
                 for name, paths, desc in FOLDERS],
    }
    environment = {
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL,
                             "taiwan-open-data-api/postman-env")),
        "name": "Taiwan Open Data API (template — add your key locally)",
        "values": [
            {"key": "baseUrl", "value": BASE, "type": "default", "enabled": True},
            {"key": "rapidApiKey", "value": "", "type": "secret", "enabled": True},
        ],
        "_postman_variable_scope": "environment",
    }
    os.makedirs(OUT, exist_ok=True)
    for fname, data in [
            ("taiwan-open-data.postman_collection.json", collection),
            ("taiwan-open-data.postman_environment.json", environment)]:
        with open(os.path.join(OUT, fname), "w") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        print("wrote", fname)
    return collection, environment


if __name__ == "__main__":
    build()
