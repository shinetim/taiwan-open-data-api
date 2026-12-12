"""Batch N: docs examples must be copy-paste true (complaint: examples
that don't run). Every documented /v1 path must exist in the manifest,
no ellipsis URLs, curl URLs quoted, timeout guidance present."""
import json,os,re,unittest
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
class DocsExamples(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.qs=open(os.path.join(ROOT,'docs','quickstart.md')).read()
  cls.manifest=json.load(open(os.path.join(ROOT,'api-manifest.json')))
  cls.paths={e['path'] for e in cls.manifest['endpoints']}
 def test_no_ellipsis_urls(self): self.assertNotIn('".../',self.qs)
 def test_documented_paths_exist(self):
  found=set(re.findall(r'/v1/[a-z\-/]+',self.qs))
  self.assertTrue(found);self.assertEqual(found-self.paths,set(),found-self.paths)
 def test_copy_paste_contract(self):
  for needle in ['--max-time 90','YOUR_KEY','authoritative_years','is_workday','AbortSignal.timeout(90000)','timeout=90']:
   self.assertIn(needle,self.qs)
 def test_every_endpoint_in_chooser_or_examples(self):
  for p in self.paths: self.assertIn(p,self.qs,p)
if __name__=='__main__':unittest.main()
