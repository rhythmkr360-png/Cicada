import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"}
    and shutil.which("rustc"),
    "native terrain benchmark requires Linux x86-64 and rustc",
)
class TerrainRasterTests(unittest.TestCase):
    def test_shared_edges_depth_and_full_mesh_agree(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            p = subprocess.run(
                [sys.executable, str(ROOT / "benchmarks/terrain/bench_terrain.py"),
                 "--width", "96", "--height", "64", "--grid", "12", "--runs", "6",
                 "--compare-buffer-inlining", "--compare-buffer-ranges", "--output", out],
                capture_output=True, text=True, check=True, cwd=ROOT,
            )
            result = json.loads(p.stdout)
            self.assertTrue(result["exact_color_and_depth_match"])
            self.assertEqual(result["pixels_compared"], 96 * 64 * 3)
            self.assertEqual(result["triangles"], 12 * 12 * 2)
            fallback = "Niral -O3 (buffer calls)"
            self.assertIn(fallback, result["render_ms_median"])
            self.assertIn("--no-inline-buffers", result["build_commands"][fallback])
            self.assertIn("--no-hoist-buffer-ranges", result["build_commands"]["Niral -O3 (per-access checks)"])
            self.assertEqual(len({tuple(order) for order in result["round_orders"]}), 6)
            self.assertTrue(all(v["visible_pixels"] for v in result["camera_coverage"]))
            for i in range(1, 4):
                self.assertTrue((out / f"terrain-{i}.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
                self.assertTrue((out / f"terrain-{i}-depth.png").is_file())
            self.assertEqual(json.loads((out / "terrain-results.json").read_text()), result)
