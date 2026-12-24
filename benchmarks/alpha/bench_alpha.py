#!/usr/bin/env python3
"""Measure optional proof-guided division on premultiplied RGBA input."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import os
import runpy
import shlex
import random
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CLI = ROOT / "niral.py"
SRC = HERE / "unpremultiply.nr"


def rgba_fixture(pixels, seed):
    rng = random.Random(seed)
    out = bytearray()
    for _ in range(pixels):
        a = rng.randrange(256)
        out.extend((rng.randrange(a + 1), rng.randrange(a + 1), rng.randrange(a + 1), a))
    return bytes(out)


def reference(data):
    straight = bytearray(data)
    total = 0
    for i in range(0, len(data), 4):
        a = data[i+3]
        if a:
            for j in range(i, i+3):
                straight[j] = (data[j] * 255 + a // 2) // a
                total += straight[j]
    return bytes(straight), str(total)


def run(args):
    return subprocess.run([str(a) for a in args], text=True, capture_output=True, check=True, timeout=90).stdout.strip()


def measure(args):
    data = rgba_fixture(args.width * args.height, args.seed)
    expected, checksum = reference(data)
    # Exhaustive valid alpha/channel domain. Oppositely ordered channels
    # exercise reads, writes, carry and channel offsets in the same pixel.
    boundary = bytes(k for a in range(256) for c in range(a + 1)
                     for k in (c, a-c, c, a))
    boundary_expected, boundary_checksum = reference(boundary)
    dry = {}
    by_name = {"classic": [], "proved": []}
    cc, rust = shlex.split(os.getenv("CC", "gcc")), shlex.split(os.getenv("RUSTC", "rustc"))
    c_src = HERE / "unpremultiply.c"
    rust_src = HERE / "unpremultiply.rs"
    versions, compiler_flags = {}, {}
    if args.compare_languages:
        by_name.update({"c": [], "rust": []})
    if args.reference_niral:
        by_name["previous_proved"] = []
    if args.compare_buffer_ranges:
        by_name["proved_per_access"] = []
    orders = runpy.run_path(str(ROOT / "benchmarks/3d/bench_scene.py"))["round_orders"](list(by_name), args.runs)
    with tempfile.TemporaryDirectory(prefix="niral-alpha-") as d:
        tmp = Path(d)
        source = tmp / "input.rgba"
        source.write_bytes(data)
        boundary_input = tmp / "all-valid-channel-values.rgba"
        boundary_input.write_bytes(boundary)
        paths = {key: tmp / key for key in by_name}
        for key, exe in paths.items():
            if key in ("c", "rust"):
                if key == "c":
                    tool, inp, version = cc, c_src, ["--version"]
                    flags = ["-std=c11", "-O3", "-march=x86-64", "-Wall", "-Wextra", "-Werror"]
                else:
                    tool, inp, version = rust, rust_src, ["-vV"]
                    flags = ["--edition=2021", "-C", "opt-level=3", "-C", "codegen-units=1", "-C", "target-cpu=x86-64", "-D", "warnings"]
                run([*tool, *flags, inp, "-o", exe])
                versions[key] = run([*tool, *version])
                compiler_flags[key] = flags
                dry[key] = {"bytes": exe.stat().st_size}
            else:
                compiler = args.reference_niral.resolve() if key == "previous_proved" else CLI
                flags = [] if key == "classic" else ["--prove-division-ranges"]
                if key == "proved_per_access":
                    flags.append("--no-hoist-buffer-ranges")
                run([sys.executable, compiler, "build", SRC, "-O", "3", "-o", exe, *flags])
                report = json.loads(run([sys.executable, compiler, "opt-report", SRC, "-O", "3", *flags]))
                dry[key] = {"bytes": exe.stat().st_size,
                            "proved_u32_divisions": report["counts"].get("proved_u32_divisions", 0),
                            "proved_u16_divisions": report["counts"].get("proved_u16_divisions", 0),
                            "proved_buffer_range_loops": report["counts"].get("proved_buffer_range_loops", 0),
                            "register_buffer_bases": report["counts"].get("register_buffer_bases", 0),
                            "reused_integer_quotients": report["counts"].get("reused_integer_quotients", 0)}
                compiler_flags[key] = ["-O", "3", *flags]
            verified = tmp / (key + ".rgba")
            if run([exe, source, verified]) != checksum or verified.read_bytes() != expected:
                raise ValueError(f"{key} output differs from the independent RGBA implementation")
            boundary_output = tmp / (key + "-boundary.rgba")
            if (run([exe, boundary_input, boundary_output]) != boundary_checksum
                    or boundary_output.read_bytes() != boundary_expected):
                raise ValueError(f"{key} failed the exhaustive alpha/channel fixture")
        if dry["classic"]["proved_u32_divisions"] or dry["proved"]["proved_u32_divisions"] + dry["proved"]["proved_u16_divisions"] < 3:
            raise ValueError("compiler no longer generates the expected comparison")
        for i in range(args.warmups + args.runs):
            order = orders[(i - args.warmups) % len(orders)]
            for key in order:
                start = time.perf_counter_ns()
                actual = run([paths[key], source])
                ms = (time.perf_counter_ns() - start) / 1e6
                if actual != checksum:
                    raise ValueError(f"{key} timed checksum mismatch")
                if i >= args.warmups:
                    by_name[key].append(ms)
    pairs = [b/a for a, b in zip(by_name["classic"], by_name["proved"])]
    return {
        "scope": "single process per sample, including startup, input read, RGBA conversion and checksum; excludes builds, input generation, output file writes, and verification",
        "platform": platform.platform(), "width": args.width, "height": args.height, "seed": args.seed,
        "bytes_verified": len(expected), "boundary_pixels_verified": len(boundary_expected)//4,
        "input_sha256": hashlib.sha256(data).hexdigest(),
        "output_sha256": hashlib.sha256(expected).hexdigest(), "output_checksum": int(checksum),
        "exact_match_with_reference": True, "warmup_pairs": args.warmups, "paired_rounds": args.runs,
        "order": "balanced rotating orders; odd runs reverse every full block",
        "round_orders": orders, "compiler_versions": versions, "compiler_flags": compiler_flags,
        "cpu": next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                     if line.startswith("model name")), platform.processor()),
        "compiler_stats": dry, "median_ms": {k: statistics.median(v) for k, v in by_name.items()},
        "paired_median_proved_over_classic": statistics.median(pairs),
        "proved_faster_rounds": sum(r < 1 for r in pairs), "measurements_ms": by_name,
        "paired_median_proved_over_reference": statistics.median(
            a / b for a, b in zip(by_name["proved"], by_name["previous_proved"])
        ) if args.reference_niral else None,
        "compiler_sources_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                    for p in sorted(ROOT.glob("*.py")) if not p.name.startswith("bench")},
        "reference_compiler_sources_sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(args.reference_niral.resolve().parent.glob("*.py"))
            if not p.name.startswith("bench")} if args.reference_niral else None,
        "benchmark_sources_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in
                                     (Path(__file__), SRC, ROOT / "benchmarks/3d/bench_scene.py",
                                      *((c_src, rust_src) if args.compare_languages else ()))},
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--width", type=int, default=1024)
    p.add_argument("--height", type=int, default=1024)
    p.add_argument("--seed", type=int, default=17)
    p.add_argument("--runs", type=int, default=24)
    p.add_argument("--warmups", type=int, default=4)
    p.add_argument("--output", type=Path)
    p.add_argument("--compare-languages", action="store_true", help="also build the optimized C and Rust renderers")
    p.add_argument("--reference-niral", type=Path, help="compare the proof build from another Niral checkout")
    p.add_argument("--compare-buffer-ranges", action="store_true", help="also build with per-access buffer checks")
    args = p.parse_args()
    if args.reference_niral is not None and not args.reference_niral.is_file():
        p.error("--reference-niral must point to an existing compiler script")
    if not (args.width > 0 and args.height > 0 and args.width * args.height <= 2_097_152
            and 3 <= args.runs <= 150 and 0 <= args.warmups <= 30):
        p.error("use positive dimensions, ≤2,097,152 pixels, 3–150 pairs and 0–30 warmups")
    if platform.system() != "Linux" or platform.machine().lower() not in {"x86_64", "amd64"}:
        p.error("benchmark requires the native Linux x64 compiler and glibc")
    report = measure(args)
    raw = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(raw, encoding="utf-8")
    print(raw, end="")


if __name__ == "__main__":
    main()
