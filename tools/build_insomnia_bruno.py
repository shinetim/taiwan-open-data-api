#!/usr/bin/env python3
"""Batch AC: Insomnia + Bruno prep, generated from api-manifest.json +
openapi.json (single source of truth — do not hand-edit outputs).

Complaints solved by construction:
- Secrets leak via sync/Git/export: the RapidAPI key exists ONLY as a
  variable reference. Insomnia ships a PRIVATE sub-environment with an
  empty value (never export/sync it after filling); Bruno ships
  vars:secret with the name only (value lives in Bruno's local store),
  plus a defensive .gitignore for a stray .env.
- Runner burns quota: every folder/request/README says send one at a
  time; Bruno requests carry a pre-request empty-key guard (honestly
  scoped: verify it blocks in your Bruno version).
- Import drift: same manifest/OpenAPI source + offline parity tests as
  the Postman collection (Batch Z), so the three clients cannot drift.
"""
import json
import os
import re
import shutil
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_postman import FOLDERS, NAMES, ENABLED_OPTIONAL, BASE  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSOMNIA_OUT = os.path.join(ROOT, "examples", "insomnia")
BRUNO_OUT = os.path.join(ROOT, "examples", "bruno", "taiwan-open-data")
QUOTA = ("One request = one unit of your RapidAPI quota (free tier "
         "100/month). Send ONE request at a time — never run the whole "
         "collection to try it out. First call after idle can take "
         "~50 s (cold start): use a 90 s request timeout and retry once "
         "by hand after a timeout, never in a loop.")


def load():
    manifest = json.load(open(os.path.join(ROOT, "api-manifest.json")))
    openapi = json.load(open(os.path.join(ROOT, "openapi.json")))
    assert manifest["version"] == openapi["info"]["version"]
    by_path = {e["path"]: e for e in manifest["endpoints"]}
    ordered = [p for _, paths, _ in FOLDERS for p in paths]
    assert sorted(ordered) == sorted(by_path)
    return manifest, openapi, by_path


def params_for(path, openapi):
    out = []
    for param in openapi["paths"][path]["get"].get("parameters", []):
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
        out.append({"name": param["name"], "value": str(example),
                    "enabled": enabled, "description": desc})
    return out


def errors_for(ep):
    return ", ".join(f"{s} {c}" for s, c in
                     zip(ep["error_statuses"], ep["error_codes"]))


def _id(prefix, key):
    return prefix + uuid.uuid5(
        uuid.NAMESPACE_URL, f"taiwan-open-data-api/{key}").hex


# ---------------- Insomnia (export format 4) ----------------

def build_insomnia(manifest, openapi, by_path):
    wrk = _id("wrk_", "insomnia/workspace")
    base_env = _id("env_", "insomnia/base-env")
    key_env = _id("env_", "insomnia/private-key-env")
    resources = [
        {"_id": wrk, "_type": "workspace",
         "name": f"Taiwan Open Data API v{manifest['version']}",
         "description": ("Holidays, weather, USD/TWD via RapidAPI. "
                         + QUOTA + " Start with 0 - Start here. "
                         "Guide: examples/insomnia/README.md"),
         "parentId": None, "created": 0, "modified": 0},
        {"_id": base_env, "_type": "environment", "name": "Base Environment",
         "parentId": wrk, "isPrivate": False, "color": None,
         "data": {"baseUrl": BASE}, "dataPropertyOrder": {"&": ["baseUrl"]},
         "metaSortKey": 0, "created": 0, "modified": 0},
        {"_id": key_env, "_type": "environment",
         "name": "RapidAPI (private - add your key, never export/sync)",
         "parentId": base_env, "isPrivate": True, "color": "#b47848",
         "data": {"rapidApiKey": ""},
         "dataPropertyOrder": {"&": ["rapidApiKey"]},
         "metaSortKey": 1, "created": 0, "modified": 0},
    ]
    sort = 0
    for folder, paths, desc in FOLDERS:
        gid = _id("fld_", f"insomnia/{folder}")
        resources.append({"_id": gid, "_type": "request_group",
                          "name": folder, "description": desc,
                          "parentId": wrk, "metaSortKey": sort,
                          "created": 0, "modified": 0})
        sort += 1
        for path in paths:
            ep = by_path[path]
            resources.append({
                "_id": _id("req_", f"insomnia{path}"), "_type": "request",
                "name": f"{NAMES[path]}  ·  GET {path}",
                "description": (f"{ep['summary']}.\n\n{QUOTA}\n\n"
                                f"Errors: {errors_for(ep)}. Branch on "
                                "status + code; retryable=true means "
                                "later, not immediately."),
                "parentId": gid, "method": "GET",
                "url": "{{ _.baseUrl }}" + path,
                "parameters": [{"name": p["name"], "value": p["value"],
                                "disabled": not p["enabled"],
                                "description": p["description"]}
                               for p in params_for(path, openapi)],
                "headers": [
                    {"name": "Accept", "value": "application/json"},
                    {"name": "X-RapidAPI-Key",
                     "value": "{{ _.rapidApiKey }}",
                     "description": "Reference only - value lives in the "
                                    "PRIVATE environment, never here."},
                ],
                "body": {}, "authentication": {}, "isPrivate": False,
                "settingEncodeUrl": True, "settingRebuildPath": True,
                "settingFollowRedirects": "global",
                "metaSortKey": sort, "created": 0, "modified": 0})
            sort += 1
    export = {"_type": "export", "__export_format": 4,
              "__export_date": "2026-12-11T00:00:00.000Z",
              "__export_source": "taiwan-open-data-api tools/build_insomnia_bruno.py",
              "resources": resources}
    os.makedirs(INSOMNIA_OUT, exist_ok=True)
    path = os.path.join(INSOMNIA_OUT, "taiwan-open-data.insomnia.json")
    with open(path, "w") as fh:
        json.dump(export, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print("wrote", path)
    return export


# ---------------- Bruno (.bru, file per request) ----------------

BRUNO_GUARD = """script:pre-request {
  // Quota guard: an empty key cannot succeed but can still cost quota.
  // Verify this throw blocks the send in your Bruno version (README).
  const key = bru.getEnvVar("rapidApiKey");
  if (!key || !String(key).trim()) {
    throw new Error("rapidApiKey is empty - set it as a SECRET variable " +
      "in environments/rapidapi.bru (name only in the file). See README.");
  }
}"""

BRUNO_TESTS = """tests {
  test("example succeeds (HTTP 200)", function () {
    expect(res.getStatus()).to.equal(200);
  });
  test("200 carries attribution", function () {
    const body = res.getBody();
    expect(body && body.attribution).to.be.a("string").and.not.empty;
  });
}"""


def slug(text):
    return re.sub(r"-+", "-", "".join(c if c.isalnum() else "-" for c in text.lower())).strip("-")


def build_bruno(manifest, openapi, by_path):
    if os.path.isdir(BRUNO_OUT):
        shutil.rmtree(BRUNO_OUT)
    os.makedirs(os.path.join(BRUNO_OUT, "environments"))
    with open(os.path.join(BRUNO_OUT, "bruno.json"), "w") as fh:
        json.dump({"version": "1",
                   "name": f"Taiwan Open Data API v{manifest['version']}",
                   "type": "collection",
                   "ignore": ["node_modules", ".git"]}, fh, indent=2)
        fh.write("\n")
    # Secret by construction: only the NAME is in the file; Bruno keeps
    # the value in its local encrypted store, never in the .bru file.
    with open(os.path.join(BRUNO_OUT, "environments", "rapidapi.bru"),
              "w") as fh:
        fh.write("vars {\n  baseUrl: " + BASE + "\n}\n\n"
                 "vars:secret [\n  rapidApiKey\n]\n")
    with open(os.path.join(BRUNO_OUT, ".gitignore"), "w") as fh:
        fh.write("# Defence in depth: secrets never enter Git history.\n"
                 ".env\n.env.*\n!.env.sample\n*.local.bru\n")
    with open(os.path.join(BRUNO_OUT, ".env.sample"), "w") as fh:
        fh.write("# You do NOT need a .env file: rapidApiKey is a Bruno\n"
                 "# secret variable (UI). This sample only documents the\n"
                 "# name if your team standardises on process.env instead.\n"
                 "# Never commit a real .env - .gitignore already blocks it.\n"
                 "RAPIDAPI_KEY=\n")
    seq = 0
    for folder, paths, desc in FOLDERS:
        fdir = os.path.join(BRUNO_OUT, slug(folder))
        os.makedirs(fdir)
        with open(os.path.join(fdir, "folder.bru"), "w") as fh:
            fh.write("meta {\n  name: " + folder + "\n}\n\ndocs {\n  "
                     + desc + "\n  " + QUOTA + "\n}\n")
        for path in paths:
            seq += 1
            ep = by_path[path]
            lines = ["meta {", f"  name: {NAMES[path]}  ·  GET {path}",
                     "  type: http", f"  seq: {seq}", "}", "",
                     "get {", "  url: {{baseUrl}}" + path,
                     "  body: none", "  auth: none", "}", ""]
            ps = params_for(path, openapi)
            if ps:
                lines.append("params:query {")
                for p in ps:
                    prefix = "" if p["enabled"] else "~"
                    lines.append(f"  {prefix}{p['name']}: {p['value']}")
                lines += ["}", ""]
            lines += ["headers {", "  Accept: application/json",
                      "  X-RapidAPI-Key: {{rapidApiKey}}", "}", "",
                      BRUNO_GUARD, "", BRUNO_TESTS, "",
                      "docs {", f"  {ep['summary']}.",
                      "  " + QUOTA,
                      f"  Errors: {errors_for(ep)}. Branch on status + "
                      "code; retryable=true means later, not immediately.",
                      "  Disabled params (~name) are optional; omitted "
                      "year/from means current year/today.", "}", ""]
            fname = slug(NAMES[path]) + ".bru"
            with open(os.path.join(fdir, fname), "w") as fh:
                fh.write("\n".join(lines))
    print("wrote", BRUNO_OUT)
    return BRUNO_OUT


if __name__ == "__main__":
    m, o, b = load()
    build_insomnia(m, o, b)
    build_bruno(m, o, b)
