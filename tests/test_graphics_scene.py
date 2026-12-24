"""The two independent packages must compose into a depth-correct 3D scene."""
import math
import pathlib
import platform
import shutil
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROJECT = ROOT / "packages" / "graphics-scene.nproj"


def scene(*flags):
    run = subprocess.run(
        [sys.executable, str(ROOT / "cicada.py"), "run", str(PROJECT),
         "--ownership", "checked", *flags],
        cwd=ROOT, text=True, capture_output=True, check=True,
    )
    w, h, *pixels = map(int, run.stdout.splitlines())
    return w, h, pixels


def oracle(x, y):
    """Independent ray/axis-aligned-box slab intersection in object space.

    Omit rays near a projected edge, where the rasterizer's fixed-point
    coverage and the continuous ray oracle are deliberately not identical.
    """
    cx, sx, cy, sy = math.cos(-.37), math.sin(-.37), math.cos(.57), math.sin(.57)
    rotation = ((cy, 0, sy), (sx*sy, cx, -sx*cy),
                (-cx*sy, sx, cx*cy))

    def inverse(v):
        return tuple(sum(rotation[j][i] * v[j] for j in range(3)) for i in range(3))

    o = inverse((0, 0, -4.8))
    v = inverse(((x+.5-96)/180, (72-y-.5)/180, 1))
    start, end, side = -math.inf, math.inf, None
    for i in range(3):
        if abs(v[i]) < 1e-12:
            if abs(o[i]) > 1.02:
                return 0x101620
            if abs(o[i]) > .98:
                return None
            continue
        a, b = (-1-o[i])/v[i], (1-o[i])/v[i]
        positive = a > b
        if min(a, b) > start:
            start, side = min(a, b), (i, positive)
        end = min(end, max(a, b))
    if end < start:
        return 0x101620 if start-end > .04 else None
    if start <= 0 or side is None:
        return None
    axis, positive = side
    point = tuple(o[i]+start*v[i] for i in range(3))
    if any(abs(point[i]) > .98 for i in range(3) if i != axis):
        return None
    return ((0x1d829f, 0x3e7aae), (0x237087, 0xa4e8eb),
            (0x58c3d8, 0x5781bc))[axis][positive]


@unittest.skipUnless(sys.platform.startswith("linux") and platform.machine().lower() in
                     ("x86_64", "amd64"), "native Linux x64 graphics")
class GraphicsSceneTests(unittest.TestCase):
    def test_native_pipeline_and_independent_ray_oracle(self):
        w, h, pixels = scene("-O3")
        self.assertEqual((w, h, len(pixels)), (192, 144, 192*144))
        self.assertEqual(pixels[0], 0x101620)
        checked = 0
        for y in range(h):
            for x in range(w):
                expected = oracle(x, y)
                if expected is not None:
                    self.assertEqual(pixels[y*w+x], expected, f"pixel {x},{y}")
                    checked += 1
        self.assertGreater(checked, 26000)
        self.assertEqual((w, h, pixels), scene("-O0"))

    @unittest.skipUnless(shutil.which("cc"), "C reference backend needed")
    def test_reference_backend_agrees(self):
        self.assertEqual(scene("-O3"), scene("--backend", "c", "-O3"))


if __name__ == "__main__":
    unittest.main()
