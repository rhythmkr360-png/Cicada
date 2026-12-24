#!/usr/bin/env python3
"""Compile and render the reusable Cicada packages; no image library required."""
from pathlib import Path
import argparse
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / "packages" / "graphics-scene.nproj"


def render():
    result = subprocess.run(
        [sys.executable, str(ROOT / "cicada.py"), "run", str(PROJECT),
         "--ownership", "checked", "-O3"],
        check=True, capture_output=True, text=True, cwd=ROOT,
    )
    values = [int(line) for line in result.stdout.splitlines()]
    if len(values) < 2:
        raise ValueError("missing dimensions")
    width, height, *colors = values
    if not (0 < width <= 4096 and 0 < height <= 4096):
        raise ValueError("invalid dimensions")
    if len(colors) != width * height or any(not 0 <= p <= 0xffffff for p in colors):
        raise ValueError("invalid pixel stream")
    return width, height, bytes(c for p in colors for c in (p >> 16, (p >> 8) & 255, p & 255))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new PPM image path")
    args = parser.parse_args()
    w, h, pixels = render()
    with args.output.open("xb") as out:
        out.write(f"P6\n{w} {h}\n255\n".encode("ascii"))
        out.write(pixels)
    print(f"{w} × {h} image written to {args.output}")


if __name__ == "__main__":
    main()
