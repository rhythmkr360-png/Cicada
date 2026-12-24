"""Cover graph traversal, exact context rendering and scratch patch round trips."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "niral.py"
DEMO = ROOT / "examples/demo.nr"
NOTES = ROOT / "examples/demo-meaning.json"


class EditContextTests(unittest.TestCase):
    def cli(self, *args, status=0):
        proc = subprocess.run([sys.executable, CLI, *map(str, args)], capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, status, proc.stderr + proc.stdout)
        return proc.stdout

    def test_recursive_calls_name_selector_and_packed_parity(self):
        with tempfile.TemporaryDirectory() as d:
            packed = Path(d) / "demo.nb"
            self.cli("pack", DEMO, "-o", packed)
            a = json.loads(self.cli("edit-context", DEMO, 4, "--symbols", NOTES))
            b = json.loads(self.cli("edit-context", packed, "fibonacci", "--symbols", NOTES))
            self.assertEqual(a, b)
            self.assertEqual([row["id"] for row in a["direct_callers"]], [0, 4, 103])
            self.assertEqual(a["direct_callers"][1]["calls"], ["@4($0-1)", "@4($0-2)"])
            self.assertEqual(a["affected_tests"], [{"id":103,"path":[103,4]}])
            self.assertEqual([row["id"] for row in a["source"]], [4, 103])

    def test_transitive_diamond_cleanup_and_runnable_closure(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "source.nr"
            source.write_text(DEMO.read_text().replace('@1(ii)i=$0+$1','@1(ii)i=$0-$1') + '''
@20(i)i=@1($0,1)
@21(i)i=@1(1,$0)
@22(i)i=@20($0)+@21($0)
&120=@22(20)==42
&121=@20(-1)==0
&122=@2(3)==6
''', encoding="utf-8")
            report = json.loads(self.cli("edit-context", source, 1))
            self.assertEqual([row["id"] for row in report["direct_callers"]], [0,20,21,100])
            self.assertEqual(report["affected_tests"], [
                {"id":100,"path":[100,1]},{"id":120,"path":[120,22,20,1]},{"id":121,"path":[121,20,1]},
            ])
            self.assertEqual(report["unexpanded_calls"], [20,22])
            patched = json.loads(self.cli("patch", source, 1, "--expect", report["target_sha256"], "--expr", "$0+$1"))
            self.assertNotEqual(patched["sha256"], report["target_sha256"])
            self.cli("patch", source, 1, "--expect", report["target_sha256"], "--expr", "$0-$1", status=2)
            path = Path(d) / "subset.nr"
            path.write_text(self.cli("edit-context", source, 1, "--runnable", "--tiny"), encoding="utf-8")
            self.cli("check", path)
            self.assertIn("3/3 passed", self.cli("test", path))

    def test_missing_external_checks_are_not_invented(self):
        path = ROOT / "benchmarks/terrain/terrain.nr"
        report = json.loads(self.cli("edit-context", path, 4))
        self.assertEqual(report["affected_tests"], [])
        self.assertEqual([row["id"] for row in report["direct_callers"]], [5])
