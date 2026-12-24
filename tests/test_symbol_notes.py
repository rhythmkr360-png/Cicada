"""Explicit semantic metadata enriches selected inspection output only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "niral.py"
DEMO = ROOT / "examples/demo.nr"
MEANING = ROOT / "examples/demo-meaning.json"


class SymbolNotesTests(unittest.TestCase):
    def cli(self, *args, code=0):
        p = subprocess.run([sys.executable, CLI, *map(str,args)], capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, code, p.stderr)
        return p

    def test_named_inspect_matches_numeric_digest_and_only_selects_requested_code(self):
        plain = json.loads(self.cli("inspect", DEMO, 1).stdout)[0]
        row = json.loads(self.cli("inspect", DEMO, "add", "--symbols", MEANING).stdout)[0]
        self.assertEqual(row["meaning"]["params"], ["left", "right"])
        self.assertEqual({k: v for k,v in row.items() if k != "meaning"}, plain)
        tiny = self.cli("inspect", DEMO, "add", "--symbols", MEANING, "--tiny").stdout.splitlines()
        self.assertEqual(len(tiny),2)
        self.assertTrue(tiny[0].startswith("# @1 add(left, right)"))
        self.assertEqual(tiny[1], "@1(ii)i=$0+$1")
        self.assertEqual(self.cli("inspect", DEMO, 1, "--tiny").stdout, tiny[1]+"\n")
        self.assertIn("@1(ii)i: # add(left, right)", self.cli("index", DEMO, "--tiny", "--symbols", MEANING).stdout)

    def test_existing_summary_map_and_packed_source(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "demo.nb"
            self.cli("pack", DEMO, "-o", p)
            before = p.read_bytes()
            text = self.cli("inspect", p, "fibonacci", "--deps", "--symbols", MEANING, "--tiny").stdout
            self.assertIn("fibonacci(n)", text)
            self.assertEqual(p.read_bytes(), before)
            old = ROOT / "examples/demo-symbols.json"
            row = json.loads(self.cli("inspect", p, 1, "--symbols", old).stdout)[0]
            self.assertEqual(row["meaning"], {"summary":"add two signed 64-bit integers"})

    def test_limit_and_rank_explicit_symbol_descriptions(self):
        p = self.cli("index", DEMO, "--symbols", MEANING, "--query", "greatest common divisor", "--limit", 1)
        hits = json.loads(p.stdout)["symbols"]
        self.assertEqual([r["id"] for r in hits], [3])
        self.assertIn("# add", self.cli("index", DEMO, "--symbols", MEANING, "--query", "wraparound", "--tiny").stdout)
        self.assertEqual(json.loads(self.cli("index", DEMO, "--symbols", MEANING, "--query", "nonexistent").stdout)["symbols"], [])
        for flags, error in [
            (("--query", "add"), "requires at least"),
            (("--limit", "1"), "requires --query"),
            (("--symbols", MEANING, "--query", "add", "--limit", "0"), "between 1 and 50"),
            (("--symbols", MEANING, "--query", "..."), "word or number"),
        ]:
            self.assertIn(error, self.cli("index", DEMO, *flags, code=2).stderr)

    def test_conflicts_bad_fields_and_wrong_arity_are_explained(self):
        with tempfile.TemporaryDirectory() as folder:
            p, q = Path(folder) / "symbols.json", Path(folder) / "more.json"
            for content, expected in [
                ('{"1":"left","1":"right"}', "duplicate key"),
                ('{"1":{"name":"thing","params":[]}}', "list exactly 2"),
                ('{"1":{"name":"thing"},"2":{"name":"thing"}}', "duplicate function name"),
                ('{"1":{"summary":"more\\ntext"}}', "printable line"),
                ('{"1":{"not_real":"text"}}', "unknown fields"),
                ('{"99":"unused"}', "unknown function/test ID 99"),
            ]:
                with self.subTest(content=content):
                    p.write_text(content, encoding="utf-8")
                    self.assertIn(expected, self.cli("index", DEMO, "--symbols", p, code=2).stderr)
            p.write_text('{"1":"one"}')
            q.write_text('{"1":"also one"}')
            self.assertIn("duplicate notes for @1", self.cli("index", DEMO, "--symbols", p, "--symbols", q, code=2).stderr)
