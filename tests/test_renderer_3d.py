import json
from pathlib import Path
import platform
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"},
    "native benchmark requires Linux x86-64",
)
class OptimizedRayTracingTests(unittest.TestCase):
    def test_reference_and_optimized_pixels_match_in_both_sqrt_modes(self):
        for flags in ([], ["--hardware-sqrt"]):
            with self.subTest(flags=flags):
                output = subprocess.run(
                    [sys.executable, str(ROOT / "benchmarks/3d/compare_renderer.py"),
                     "--width", "37", "--height", "29", "--runs", "3", "--warmups", "0", *flags],
                    capture_output=True, text=True, check=True, cwd=ROOT,
                )
                result = json.loads(output.stdout)
                self.assertTrue(result["exact_pixel_match"])
                self.assertEqual(result["pixels_compared"], 37 * 29)
                self.assertEqual(result["samples_per_pixel"], 4)
                self.assertEqual(len(result["rounds"]), 3)
                self.assertNotEqual(*result["scene_sources_sha256"].values())
