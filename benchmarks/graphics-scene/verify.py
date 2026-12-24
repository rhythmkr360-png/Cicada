#!/usr/bin/env python3
"""Verify identical rendered output and optional application source token counts."""
import argparse
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
COMPACT = ROOT / "packages" / "apps" / "graphics-scene.cicada"
EXPLICIT = pathlib.Path(__file__).with_name("explicit.cicada")


def render(project):
    output = subprocess.check_output(
        [sys.executable, str(ROOT / "cicada.py"), "run", str(project),
         "--ownership", "checked", "-O3"], cwd=ROOT, text=True
    )
    w, h, *colors = map(int, output.splitlines())
    assert len(colors) == w*h and all(0 <= c <= 0xffffff for c in colors)
    return f"P6\n{w} {h}\n255\n".encode() + bytes(
        u for c in colors for u in (c >> 16, (c >> 8) & 255, c & 255)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tokens", action="store_true", help="count with tiktoken")
    args = parser.parse_args()
    original = ROOT / "packages"
    compact = render(original / "graphics-scene.nproj")
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp)
        for name in ("geometry3d", "gfx"):
            shutil.copytree(original / name, path / name)
        for name in ("graphics-scene.nproj", "graphics-scene.nlock"):
            shutil.copy2(original / name, path / name)
        (path / "apps").mkdir()
        shutil.copy2(EXPLICIT, path / "apps" / COMPACT.name)
        explicit = render(path / "graphics-scene.nproj")
    assert explicit == compact, "different render"
    report = {"pixels": 192*144, "ppm_sha256": hashlib.sha256(compact).hexdigest(),
              "identical": True}
    if args.tokens:
        import tiktoken
        report["source_tokens"] = {
            enc: {name: len(tiktoken.get_encoding(enc).encode(file.read_text()))
                  for name, file in (("explicit", EXPLICIT), ("compact", COMPACT))}
            for enc in ("o200k_base", "cl100k_base")
        }
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
