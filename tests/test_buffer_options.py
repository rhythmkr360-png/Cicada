"""CLI and reproducibility checks for configurable checked buffer inlining."""
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "niral.py"


@unittest.skipUnless(
    platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"},
    "native checked buffers require Linux x86-64",
)
class BufferInliningOptions(unittest.TestCase):
    def test_opt_report_and_equivalent_program_bytecode(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            source = d / "app.nr"
            packed = d / "app.nb"
            refs = {k: d / k for k in ("calls", "inline", "packed_inline")}
            source.write_text("@0()i{$0:=x0(9);!x8($0,1,42);!x7($0,1);!x1($0);x4($0);^0;}\n")

            def run(*args):
                return subprocess.check_output([sys.executable, CLI, *args], text=True)

            report = json.loads(run("opt-report", source, "-O", "3"))
            fallback = json.loads(run("opt-report", source, "-O", "3", "--no-inline-buffers"))
            compact = json.loads(run("opt-report", source, "-O", "s"))
            self.assertEqual(report["counts"]["inlined_checked_buffer_accesses"], 3)
            self.assertNotIn("inlined_checked_buffer_accesses", fallback["counts"])
            self.assertNotIn("inlined_checked_buffer_accesses", compact["counts"])

            run("pack", source, "-o", packed)
            run("build", source, "-O", "3", "--no-inline-buffers", "-o", refs["calls"])
            run("build", source, "-O", "3", "-o", refs["inline"])
            run("build", packed, "-O", "3", "-o", refs["packed_inline"])
            self.assertEqual(refs["inline"].read_bytes(), refs["packed_inline"].read_bytes())
            self.assertNotEqual(refs["inline"].read_bytes(), refs["calls"].read_bytes())
            for exe in refs.values():
                self.assertEqual(subprocess.check_output([exe], text=True), "42\n42\n9\n")
