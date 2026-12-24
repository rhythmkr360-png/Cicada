"""Pin byte-equality for the cross-language RGBA benchmark."""
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(platform.system() == "Linux"
                     and platform.machine().lower() in {"x86_64", "amd64"}
                     and shutil.which("gcc") and shutil.which("rustc"),
                     "normal Linux x64, GCC, and rustc required")
class AlphaLanguageTests(unittest.TestCase):
    def test_all_compilers_match_python_on_exact_vectors(self):
        proc = subprocess.run([sys.executable, ROOT/"benchmarks/alpha/bench_alpha.py",
            "--width", "37", "--height", "29", "--runs", "4", "--warmups", "0",
            "--compare-languages", "--compare-buffer-ranges"],
            cwd=ROOT, text=True, capture_output=True, check=True, timeout=40)
        r = json.loads(proc.stdout)
        self.assertTrue(r["exact_match_with_reference"])
        self.assertEqual(r["boundary_pixels_verified"], 32896)
        self.assertEqual(r["bytes_verified"], 37*29*4)
        self.assertEqual(set(r["median_ms"]), {"classic", "proved", "c", "rust", "proved_per_access"})
        self.assertGreater(r["compiler_stats"]["proved"]["proved_buffer_range_loops"], 0)
        self.assertEqual(r["compiler_stats"]["proved"]["reused_integer_quotients"], 2)
        self.assertEqual(r["compiler_stats"]["proved_per_access"]["proved_buffer_range_loops"], 0)
