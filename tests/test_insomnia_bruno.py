"""Batch AC: Insomnia + Bruno parity/secret/quota tests (offline)."""
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_insomnia_bruno as bib  # noqa: E402

SECRETISH = re.compile(r"(sk-|api[_-]?key\s*[:=]\s*[A-Za-z0-9]{16,}|"
                       r"X-RapidAPI-Key:\s*(?!\{\{)[A-Za-z0-9])")


class TestInsomniaBruno(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest, cls.openapi, cls.by_path = bib.load()
        cls.insomnia = bib.build_insomnia(cls.manifest, cls.openapi,
                                          cls.by_path)
        bib.build_bruno(cls.manifest, cls.openapi, cls.by_path)
        cls.bruno_files = {}
        for dirpath, _, files in os.walk(bib.BRUNO_OUT):
            for f in files:
                p = os.path.join(dirpath, f)
                cls.bruno_files[os.path.relpath(p, bib.BRUNO_OUT)] = \
                    open(p).read()

    def test_insomnia_structure_and_parity(self):
        res = self.insomnia["resources"]
        self.assertEqual(self.insomnia["__export_format"], 4)
        reqs = [r for r in res if r["_type"] == "request"]
        self.assertEqual(len(reqs), 10)
        paths = {r["url"].replace("{{ _.baseUrl }}", "") for r in reqs}
        self.assertEqual(paths, set(self.by_path))
        ids = [r["_id"] for r in res]
        self.assertEqual(len(ids), len(set(ids)))
        by_id = {r["_id"]: r for r in res}
        for r in res:  # every parent resolves (workspace root excepted)
            if r["parentId"] is not None:
                self.assertIn(r["parentId"], by_id)
        for r in reqs:
            self.assertEqual(r["method"], "GET")
            hdr = {h["name"]: h["value"] for h in r["headers"]}
            self.assertEqual(hdr["X-RapidAPI-Key"], "{{ _.rapidApiKey }}")
            path = r["url"].replace("{{ _.baseUrl }}", "")
            expect = bib.params_for(path, self.openapi)
            got = [(p["name"], p["value"], not p["disabled"])
                   for p in r["parameters"]]
            self.assertEqual(got, [(p["name"], p["value"], p["enabled"])
                                   for p in expect], path)
            self.assertIn("quota", r["description"])

    def test_insomnia_key_private_and_empty(self):
        envs = [r for r in self.insomnia["resources"]
                if r["_type"] == "environment"]
        key_envs = [e for e in envs if "rapidApiKey" in e["data"]]
        self.assertEqual(len(key_envs), 1)
        self.assertTrue(key_envs[0]["isPrivate"])
        self.assertEqual(key_envs[0]["data"]["rapidApiKey"], "")
        blob = json.dumps(self.insomnia)
        self.assertNotRegex(blob, SECRETISH)

    def test_bruno_parity(self):
        reqs = {k: v for k, v in self.bruno_files.items()
                if k.endswith(".bru") and "folder.bru" not in k
                and "environments" not in k}
        self.assertEqual(len(reqs), 10)
        paths = set()
        seqs = []
        for name, text in reqs.items():
            m = re.search(r"url: \{\{baseUrl\}\}(/\S+)", text)
            self.assertIsNotNone(m, name)
            paths.add(m.group(1))
            seqs.append(int(re.search(r"seq: (\d+)", text).group(1)))
            self.assertIn("X-RapidAPI-Key: {{rapidApiKey}}", text)
            self.assertIn("bru.getEnvVar", text)          # empty-key guard
            self.assertIn("to.equal(200)", text)          # must succeed
            self.assertIn("attribution", text)
            self.assertIn("quota", text)
            for p in bib.params_for(m.group(1), self.openapi):
                prefix = "" if p["enabled"] else "~"
                self.assertIn(f"{prefix}{p['name']}: {p['value']}", text,
                              (name, p))
        self.assertEqual(paths, set(self.by_path))
        self.assertEqual(sorted(seqs), list(range(1, 11)))

    def test_bruno_secret_name_only_and_gitignore(self):
        env = self.bruno_files["environments/rapidapi.bru"]
        self.assertIn("vars:secret [\n  rapidApiKey\n]", env)
        self.assertNotRegex(env, r"rapidApiKey\s*[:=]")
        self.assertIn(".env", self.bruno_files[".gitignore"])
        self.assertIn("RAPIDAPI_KEY=\n", self.bruno_files[".env.sample"])
        for name, text in self.bruno_files.items():
            self.assertNotRegex(text, SECRETISH, name)

    def test_readmes_warn_quota_timeout_rotation(self):
        for rel in ("examples/insomnia/README.md",
                    "examples/bruno/README.md"):
            text = open(os.path.join(ROOT, rel)).read()
            for needle in ("90 s", "quota", "rotate", "not yet"):
                self.assertIn(needle, text, (rel, needle))


if __name__ == "__main__":
    unittest.main()
