#!/usr/bin/env python3
"""Benchmark an indexed CPU terrain renderer in optimized Niral and Rust."""
from __future__ import annotations

import argparse
import hashlib
import json
import itertools
import os
from pathlib import Path
import platform
import shlex
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import time
import zlib


ROOT = Path(__file__).resolve().parent
DEFAULT_COMPILER = ROOT.parents[1] / "niral.py"
MAGIC = 0x54455252
RGB_RANGE = 1 << 24
CAMERAS = ((256, 0), (217, 136), (183, -179))


def words(*items: int) -> bytes:
    return struct.pack("<" + "q" * len(items), *items)


def encode(w, h, vertices, triangles, cameras):
    return b"".join(
        [words(MAGIC, w, h, len(vertices), len(triangles), len(cameras))]
        + [words(*items) for items in (*vertices, *triangles, *cameras)]
    )


def terrain(w, h, grid, seed):
    # Generate input once outside the benchmark. Everything after loading,
    # including per-view transforms and rasterization, runs in each executable.
    spread = min(w, h) * 7
    heights = []
    state = seed & 0xFFFF_FFFF
    noise = []
    for _ in range(81):
        state = (1664525 * state + 1013904223) & 0xFFFF_FFFF
        noise.append((state >> 24) % 61 - 30)

    def peak(x, z, px, pz, radius, amplitude):
        radius_sq = radius * radius
        inside = max(0, radius_sq - (x - px) ** 2 - (z - pz) ** 2)
        return amplitude * inside**2 // radius_sq**2

    vertices = []
    n = grid + 1
    for row in range(n):
        z = 2048 * row // grid - 1024
        nz, tz = divmod(8 * row, grid)
        nz = min(nz, 7)
        if row == grid:
            tz = grid
        for col in range(n):
            x = 2048 * col // grid - 1024
            nx, tx = divmod(8 * col, grid)
            nx = min(nx, 7)
            if col == grid:
                tx = grid
            i = nz * 9 + nx
            n0 = noise[i] * (grid - tx) + noise[i + 1] * tx
            n1 = noise[i + 9] * (grid - tx) + noise[i + 10] * tx
            base = (n0 * (grid - tz) + n1 * tz) // (grid * grid)
            height = (base
                      + peak(x, z, -480, -180, 720, 432)
                      + peak(x, z, 370, 150, 650, 348)
                      + peak(x, z, 720, -580, 520, 230)
                      + peak(x, z, -660, 570, 460, 178)
                      - peak(x, z, -80, 240, 480, 84))
            heights.append(height)
            vertices.append((x * spread // 1024, height * spread // 1024, z * spread // 1024))

    def shade(a, b, c):
        elevation = (heights[a] + heights[b] + heights[c]) // 3
        x, y, z = vertices[a]
        ux, uy, uz = (vertices[b][i] - (x, y, z)[i] for i in range(3))
        vx, vy, vz = (vertices[c][i] - (x, y, z)[i] for i in range(3))
        normal_x, normal_y, normal_z = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        if normal_y < 0:
            normal_x, normal_y, normal_z = -normal_x, -normal_y, -normal_z
        slope = abs(normal_x) + abs(normal_z)
        light = 190 + (normal_x * 55 - normal_z * 45) // max(1, normal_y + slope)
        if elevation > 310:
            base = (207, 210, 181)
        elif slope > normal_y * 2 or elevation > 235:
            base = (156, 144, 107)
        elif elevation < -6:
            base = (73, 123, 117)
        else:
            base = (98, 140, 78)
        r, g, b = (max(0, min(255, channel * light // 200)) for channel in base)
        return (r << 16) + (g << 8) + b

    triangles = []
    for row in range(grid):
        for col in range(grid):
            a = row * n + col
            b, c, d = a + 1, a + n, a + n + 1
            triangles.append((a, b, d, shade(a, b, d)))
            triangles.append((a, d, c, shade(a, d, c)))
    return encode(w, h, vertices, triangles, CAMERAS)


def fixture():
    """Independent hand-worked case: shared edge, reverse winding, clipping and depth."""
    vertices = []
    triangles = []
    colors = (0xA12211, 0x335588, 0x1688B3, 0x11CC37, 0xFF44CC)

    def triangle(screen_xy, z, color):
        # Identity yaw: sx=32+x; sy=32+3z/5-y in this 4×4 viewport.
        start = len(vertices)
        vertices.extend((x - 32, 32 + 3 * z // 5 - y, z) for x, y in screen_xy)
        triangles.append((start, start + 1, start + 2, color))

    triangle([(0, 0), (48, 0), (48, 48)], 0, colors[0])
    triangle([(0, 0), (48, 48), (0, 48)], 0, colors[1])
    triangle([(16, 16), (16, 48), (48, 16)], -100, colors[2])
    triangle([(-32, 48), (64, 48), (64, 96)], 0, colors[3])
    # Far layer after near layer cannot overwrite it; same outline.
    triangle([(16, 16), (48, 16), (16, 48)], 100, colors[4])
    # Degenerate triangle cannot overwrite anything.
    triangle([(16, 16), (48, 16), (48, 16)], -100, colors[4])
    expected = []
    for row in range(4):
        for col in range(4):
            py = row * 16 + 8
            depth = 65504 + py
            if row == 3:
                color = colors[3]
            elif col == 3:
                depth, color = 0, 0
            elif row == col == 1:
                depth, color = depth - 140, colors[2]
            else:
                color = colors[0] if col >= row else colors[1]
            expected.append(depth * RGB_RANGE + color)
    return encode(4, 4, vertices, triangles, [(256, 0)]), words(*expected)


def execute(cmd):
    p = subprocess.run([str(p) for p in cmd], capture_output=True, text=True, timeout=120)
    if p.returncode:
        raise RuntimeError(f"{Path(cmd[0]).name} exited {p.returncode}: {(p.stderr or p.stdout).strip()}")
    return p.stdout.strip()


def assert_pixels(actual, expected, w, h, label):
    if len(actual) != len(expected):
        raise RuntimeError(f"{label}: expected {len(expected)} framebuffer bytes, got {len(actual)}")
    if actual != expected:
        target = next(i for i, (a, b) in enumerate(zip(actual, expected)) if a != b) // 8
        frame, sample = divmod(target, w * h)
        y, x = divmod(sample, w)
        got, want = (struct.unpack_from("<q", data, target * 8)[0] for data in (actual, expected))
        raise RuntimeError(f"{label}: frame {frame}, pixel ({x}, {y}), expected depth/RGB {divmod(want, RGB_RANGE)}, got {divmod(got, RGB_RANGE)}")


def checksum(data):
    v = 0
    for (sample,) in struct.iter_unpack("<q", data):
        v = (v * 31 + sample) & ((1 << 64) - 1)
    return str(v if v < (1 << 63) else v - (1 << 64))


def png(path, w, h, rgb):
    def chunk(k, v):
        return struct.pack(">I", len(v)) + k + v + struct.pack(">I", zlib.crc32(k + v) & 0xffffffff)

    scan = b"".join(b"\0" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(scan, 6)) + chunk(b"IEND", b""))


def previews(out, data, w, h, views):
    coverage = []
    frame_size = w * h * 8
    for i in range(views):
        samples = [v for (v,) in struct.iter_unpack("<q", data[i * frame_size:(i + 1) * frame_size])]
        selected = [v // RGB_RANGE for v in samples if v != 0]
        if not selected:
            raise RuntimeError(f"frame {i} is blank")
        near, far = min(selected), max(selected)
        coverage.append({"visible_pixels": len(selected), "nearest_depth": near, "farthest_depth": far})
        color, depth = bytearray(), bytearray()
        span = max(1, far - near)
        for j, v in enumerate(samples):
            if v != 0:
                color.extend((v % RGB_RANGE).to_bytes(3, "big"))
                shade = 232 - (v // RGB_RANGE - near) * 192 // span
                depth.extend((shade, shade, shade))
            else:
                y = j // w
                color.extend((24 + 14 * y // h, 33 + 17 * y // h, 38 + 18 * y // h))
                depth.extend((0, 0, 0))
        png(out / f"terrain-{i + 1}.png", w, h, color)
        png(out / f"terrain-{i + 1}-depth.png", w, h, depth)
    return coverage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=400)
    parser.add_argument("--grid", type=int, default=128, help="terrain quads per side")
    parser.add_argument("--seed", type=int, default=20261221)
    parser.add_argument("--runs", type=int, default=8)
    parser.add_argument("--compare-buffer-inlining", action="store_true",
                        help="add an otherwise identical Niral -O3 build with inline buffer access disabled")
    parser.add_argument("--compare-buffer-ranges", action="store_true",
                        help="add a Niral -O3 build with range-loop optimization disabled")
    parser.add_argument("--niral", type=Path, default=DEFAULT_COMPILER, help="alternate path to niral.py")
    parser.add_argument("--reference-niral", type=Path, help="add a -O3 build from another Niral checkout")
    parser.add_argument("--compare-register-arithmetic", action="store_true",
                        help="add a Niral -O3 build with additional integer register scheduling disabled")
    # Reuse the existing ignored 3D output directory.
    parser.add_argument("--output", type=Path, default=ROOT.parent / "3d" / "run" / "terrain")
    args = parser.parse_args()
    if args.reference_niral is not None and not args.reference_niral.is_file():
        parser.error("--reference-niral must point to an existing compiler script")
    w, h, grid = args.width, args.height, args.grid
    if not (16 <= w <= 1024 and 16 <= h <= 1024 and 2 <= grid <= 256 and 3 <= args.runs <= 100):
        parser.error("width and height 16..1024; grid 2..256; runs 3..100")
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("Niral's native buffer runtime currently requires Linux x86-64 with glibc")
    rustc = shlex.split(os.getenv("RUSTC", "rustc"))
    if not rustc or not shutil.which(rustc[0]):
        parser.error("rustc required; install a stable Rust toolchain or set RUSTC")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    niral_src, rust_src = ROOT / "terrain.nr", ROOT / "terrain.rs"
    mesh = terrain(w, h, grid, args.seed)
    fixture_input, fixture_expected = fixture()

    with tempfile.TemporaryDirectory() as temp:
        td = Path(temp)
        input_path, fixture_path = td / "terrain.bin", td / "check.bin"
        niral_exe, rust_exe = td / "niral-terrain", td / "rust-terrain"
        input_path.write_bytes(mesh)
        fixture_path.write_bytes(fixture_input)
        build = {
            "Niral -O3": [sys.executable, args.niral.resolve(), "build", niral_src, "-O", "3", "-o", niral_exe],
            "Rust -O3": [*rustc, "--edition=2021", "-C", "opt-level=3", "-C", "codegen-units=1", "-C", "target-cpu=x86-64", rust_src, "-o", rust_exe],
        }
        niral_name, rust_name = "Niral -O3", "Rust -O3"
        fallback_name = "Niral -O3 (buffer calls)"
        old_range_name = "Niral -O3 (per-access checks)"
        executables = {niral_name: niral_exe, rust_name: rust_exe}
        if args.compare_buffer_inlining:
            fallback = td / "niral-terrain-buffer-calls"
            executables[fallback_name] = fallback
            build[fallback_name] = [*build[niral_name][:-1], fallback, "--no-inline-buffers"]
        if args.compare_buffer_ranges:
            fallback_range = td / "niral-terrain-per-access"
            executables[old_range_name] = fallback_range
            build[old_range_name] = [*build[niral_name][:-1], fallback_range, "--no-hoist-buffer-ranges"]
        ref_name = "Niral -O3 (reference compiler)"
        if args.reference_niral is not None:
            ref = td / "niral-terrain-reference"
            executables[ref_name] = ref
            build[ref_name] = [sys.executable, args.reference_niral.resolve(), "build", niral_src, "-O", "3", "-o", ref]
        no_regs_name = "Niral -O3 (classic integer scheduling)"
        if args.compare_register_arithmetic:
            unscheduled = td / "niral-terrain-classic-integer"
            executables[no_regs_name] = unscheduled
            build[no_regs_name] = [*build[niral_name][:-1], unscheduled, "--no-register-arithmetic"]
        for cmd in build.values():
            execute(cmd)

        # Independent exact 4×4 oracle, plus full terrain equality.
        expected_4x4 = checksum(fixture_expected)
        actual = {}
        printed = {}
        for name, exe in executables.items():
            fixture_output = td / f"{exe.name}-fixture.bin"
            frame_output = td / f"{exe.name}-terrain.bin"
            reported = execute([exe, fixture_path, fixture_output])
            assert_pixels(fixture_output.read_bytes(), fixture_expected, 4, 4, name + " fixture")
            if reported != expected_4x4:
                raise RuntimeError(f"{name}: reviewed fixture checksum differs")
            printed[name] = execute([exe, input_path, frame_output])
            actual[name] = frame_output.read_bytes()
        rendered = actual[rust_name]
        for name, payload in actual.items():
            if name != rust_name:
                assert_pixels(payload, rendered, w, h, name + " terrain")
        nviews = len(CAMERAS)
        if len(rendered) != w * h * nviews * 8:
            raise RuntimeError("terrain output length invalid")
        hsh = checksum(rendered)
        if any(v != hsh for v in printed.values()):
            raise RuntimeError("terrain checksum doesn't match the image data")
        coverage = previews(out, rendered, w, h, nviews)

        # Same binaries as the image check. Omit the output path when warming
        # and timing so neither language writes the framebuffer to a file.
        for exe in executables.values():
            if execute([exe, input_path]) != hsh:
                raise RuntimeError("terrain warm-up checksum changed")
        results = {name: [] for name in executables}
        ratios = []
        orders = list(itertools.permutations(executables))
        for run in range(args.runs):
            order = orders[run % len(orders)]
            for name in order:
                start = time.perf_counter_ns()
                digest = execute([executables[name], input_path])
                elapsed = (time.perf_counter_ns() - start) / 1e6
                if digest != hsh:
                    raise RuntimeError(f"{name}: timed checksum changed")
                results[name].append(elapsed)
            ratios.append(results[niral_name][-1] / results[rust_name][-1])

        cpu = platform.processor()
        if Path("/proc/cpuinfo").exists():
            cpu = next((s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                        if s.startswith("model name")), cpu)
        result = {
            "workload": "indexed orthographic terrain transform and depth-buffer rasterization",
            "platform": platform.platform(),
            "cpu": cpu,
            "python": platform.python_version(),
            "rustc": execute([*rustc, "-vV"]),
            "build_commands": {name: [str(a).replace(str(td), "<temp>") for a in cmd] for name, cmd in build.items()},
            "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in (niral_src, rust_src, Path(__file__))},
            "compiler_sources_sha256": {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(args.niral.resolve().parent.glob("*.py"))
                if not p.name.startswith("bench")
            },
            "threads": 1, "gpu": False, "width": w, "height": h, "grid": grid, "seed": args.seed,
            "vertices": (grid + 1) ** 2, "triangles": 2 * grid * grid, "cameras_q8": CAMERAS,
            "camera_coverage": coverage,
            "checked_fixture": "independent 4×4 color/depth oracle",
            "exact_color_and_depth_match": True, "pixels_compared": w * h * nviews,
            "input_sha256": hashlib.sha256(mesh).hexdigest(),
            "packed_depth_rgb_sha256": hashlib.sha256(rendered).hexdigest(),
            "checksum_i64": int(hsh), "paired_rounds": args.runs,
            "render_ms_median": {name: round(statistics.median(v), 3) for name, v in results.items()},
            "measurements_ms": {name: [round(x, 3) for x in v] for name, v in results.items()},
            "niral_over_rust_paired_median_ratio": round(statistics.median(ratios), 4),
            "round_orders": [list(orders[i % len(orders)]) for i in range(args.runs)],
            "executable_bytes": {name: exe.stat().st_size for name, exe in executables.items()},
            "scope": "One process per sample, with all views per process. Includes startup, shared input file read, viewport transforms, triangle rasterization, and checksum; excludes compilation, terrain input generation, framebuffer serialization, PNG writing and pixel/depth verification.",
        }
        if args.compare_buffer_inlining:
            pairs = list(zip(results[niral_name], results[fallback_name]))
            result["inline_vs_calls_paired_median_ratio"] = round(statistics.median(a / b for a, b in pairs), 4)
            result["inline_faster_rounds"] = sum(a < b for a, b in pairs)
        if args.compare_buffer_ranges:
            pairs = list(zip(results[niral_name], results[old_range_name]))
            result["ranges_vs_per_access_paired_median_ratio"] = round(statistics.median(a / b for a, b in pairs), 4)
            result["ranges_faster_rounds"] = sum(a < b for a, b in pairs)
        if args.reference_niral is not None:
            pairs = list(zip(results[niral_name], results[ref_name]))
            result["candidate_vs_reference_paired_median_ratio"] = round(statistics.median(a / b for a, b in pairs), 4)
            result["candidate_faster_rounds"] = sum(a < b for a, b in pairs)
            result["reference_compiler_sources_sha256"] = {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(args.reference_niral.resolve().parent.glob("*.py"))
                if not p.name.startswith("bench")
            }
        if args.compare_register_arithmetic:
            pairs = list(zip(results[niral_name], results[no_regs_name]))
            result["register_arithmetic_paired_median_ratio"] = round(statistics.median(a / b for a, b in pairs), 4)
            result["register_arithmetic_faster_rounds"] = sum(a < b for a, b in pairs)
    payload = json.dumps(result, indent=2) + "\n"
    (out / "terrain-results.json").write_text(payload, encoding="utf-8")
    print(payload, end="")


if __name__ == "__main__":
    main()
