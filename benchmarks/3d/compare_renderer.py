#!/usr/bin/env python3
"""Compare the reference and optimized Niral ray tracers on one compiler."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import statistics
import sys
import tempfile

import bench_scene as bench


def source_with_mode(path: Path, hardware: bool) -> str:
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    if hardware:
        indices = [i for i, line in enumerate(lines) if line.startswith("@2(d)d")]
        if len(indices) != 1:
            raise ValueError(f"{path.name}: expected one square-root routine")
        lines[indices[0]] = "@2(d)d{?$0<=0.0{^0.0;}^s($0);}\n"
    return "".join(lines) + bench.RUNTIME_MAIN


def compare(width: int, height: int, runs: int, warmups: int, hardware: bool) -> dict:
    scene = bench.ROOT / "scene"
    sources = {"reference": scene / "scene.nr", "optimized": scene / "scene-fast.nr"}
    with tempfile.TemporaryDirectory(prefix="niral-renderer-") as tmp:
        work = Path(tmp)
        commands = {}
        for name, source in sources.items():
            program = work / f"{name}.nr"
            executable = work / name
            program.write_text(source_with_mode(source, hardware), encoding="utf-8")
            bench.execute([sys.executable, bench.COMP, "build", program, "-O", "3", "-o", executable])
            commands[name] = [executable, str(width), str(height)]
        rgb, checksum = bench.render([*commands["reference"], "pixels"], width, height)
        digest = hashlib.sha256(rgb).hexdigest()
        if (width, height) == (640, 360) and digest != bench.REFERENCE_640_360:
            raise ValueError("reference does not match the historical 640×360 image")
        _, actual = bench.render([*commands["optimized"], "pixels"], width, height, rgb)
        if actual != checksum:
            raise ValueError("optimized image has a different checksum")
        rounds = bench.measure(commands, checksum, runs, warmups)
        med = {k: statistics.median(row["ms"][k] for row in rounds) for k in commands}
    return {
        "comparison": "same Niral -O3 compiler, reference vs optimized renderer",
        "sqrt": "hardware" if hardware else "scaled Newton",
        "host": bench.cpu_details(),
        "width": width, "height": height,
        "pixels_compared": width * height,
        "samples_per_pixel": 4,
        "exact_pixel_match": True,
        "rgb24_sha256": digest,
        "checksum_signed_i64": checksum,
        "compiler_sources_sha256": {
            p.name: bench.file_hash(p) for p in sorted(bench.COMP.parent.glob("*.py"))
            if not p.name.startswith("bench")
        },
        "scene_sources_sha256": {k: bench.file_hash(path) for k, path in sources.items()},
        "warmup_rounds": warmups,
        "measurement": "single-thread native render including process start, arguments, checksum and exit; excludes builds, pixel verification and image I/O",
        "median_ms": med,
        "optimized_elapsed_reduction_pct": 100 * (1 - med["optimized"] / med["reference"]),
        "optimized_faster_rounds": sum(row["ms"]["optimized"] < row["ms"]["reference"] for row in rounds),
        "rounds": rounds,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=360)
    parser.add_argument("--runs", type=int, default=12)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--hardware-sqrt", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not (1 <= args.width <= 4096 and 1 <= args.height <= 4096 and args.runs >= 3 and args.warmups >= 0):
        parser.error("dimensions must be 1..4096, --runs >=3 and --warmups >=0")
    result = compare(args.width, args.height, args.runs, args.warmups, args.hardware_sqrt)
    report = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
    print(report, end="")


if __name__ == "__main__":
    main()
