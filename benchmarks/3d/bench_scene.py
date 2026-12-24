#!/usr/bin/env python3
"""Compare the same single-threaded CPU ray tracer in Niral, optimized Rust and C.

Run on Linux x86-64 with glibc. No external Python packages are needed.
Check every output pixel from each executable before collecting any timings.
"""
from __future__ import annotations

import argparse
import hashlib
import json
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
COMP = ROOT.parents[1] / "niral.py"
SRC = ROOT / "scene" / "scene.nr"
C_SRC = SRC.with_suffix(".c")
RUST_SRC = SRC.with_suffix(".rs")
REFERENCE_640_360 = "03afa9d5ef61d2eb64f56138786169556027c6a8b4052ef1c314d1c0e639ddd6"

# Read dimensions and the optional output mode at runtime, exactly like C/Rust.
# Kept out of scene.nr so old compilers can still compile the original fixed
# entry point. Numeric slot 14/15 are local function IDs after render (@13).
RUNTIME_MAIN = """
@14(i)i{
 $1:=x11($0);$2:=x1($1);?$2<1||$2>4{x4($1);^0;}
 $3:=0;$4:=0;
 ~$3<$2{$5:=x2($1,$3)-48;?$5<0||$5>9{x4($1);^0;}
  $4=$4*10+$5;$3=$3+1;}
 x4($1);^$4;
}
@15(i)b{
 $1:=x11($0);$2:=F;
 ?x1($1)==6{$2=x2($1,0)==112&&x2($1,1)==105&&x2($1,2)==120&&x2($1,3)==101&&x2($1,4)==108&&x2($1,5)==115;}
 x4($1);^$2;
}
@0()i{
 $0:=x10();?$0<3||$0>4{^2;}
 $1:=@14(1);$2:=@14(2);?$1<1||$1>4096||$2<1||$2>4096{^2;}
 $3:=F;?$0==4{$3=@15(3);?!$3{^2;}}
 !@13($1,$2,$3);^0;
}
"""


def execute(cmd):
    """Run a short-output command; surface real compiler diagnostics on error."""
    p = subprocess.run([str(x) for x in cmd], capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"{Path(str(cmd[0])).name} exited {p.returncode}: {(p.stderr or p.stdout).strip()}")
    return p.stdout


def source(hardware=False):
    src = SRC.read_text(encoding="utf-8")
    if not hardware:
        return src
    lines = src.splitlines(keepends=True)
    positions = [i for i, line in enumerate(lines) if line.startswith("@2(d)d")]
    if len(positions) != 1:
        raise ValueError("expected exactly one scene square-root function (@2)")
    lines[positions[0]] = "@2(d)d{?$0<=0.0{^0.0;}^s($0);}\n"
    return "".join(lines)


def entry(w, h, emit, hardware=False):
    """Original fixed-input program, also used by bootstrap/verify_stage1.py."""
    return source(hardware) + f'\n@0()i{{!@13({w},{h},{"T" if emit else "F"});^0;}}\n'


def validate_render(text, w, h, expected_rgb=None):
    """Validate RGB24 stream and *recompute* its signed rolling checksum.

    Accept text for public callers or a streaming line iterator for large frames.
    Compare RGB bytes directly: equal checksum alone is not pixel equality.
    """
    it = iter(text.splitlines() if isinstance(text, (str, bytes)) else text)
    n = w * h
    if expected_rgb is not None and len(expected_rgb) != 3 * n:
        raise ValueError("incorrect length for reference RGB image")
    rgb = bytearray(3 * n)
    checksum = 0
    for i in range(n):
        try:
            p = int(next(it))
        except (StopIteration, ValueError) as exc:
            raise ValueError(f"missing or invalid pixel {i} of {n}") from exc
        if not 0 <= p <= 0xffffff:
            raise ValueError(f"pixel {i} outside RGB24 range: {p}")
        j = 3 * i
        rgb[j:j + 3] = p.to_bytes(3, "big")
        if expected_rgb is not None and rgb[j:j + 3] != expected_rgb[j:j + 3]:
            ref = int.from_bytes(expected_rgb[j:j + 3], "big")
            raise ValueError(f"RGB pixel mismatch at ({i % w}, {i // w}): expected #{ref:06x}, got #{p:06x}")
        checksum = (checksum * 31 + p) & ((1 << 64) - 1)
    if checksum >= (1 << 63):
        checksum -= 1 << 64
    try:
        claimed = int(next(it))
    except (StopIteration, ValueError) as exc:
        raise ValueError("missing or invalid trailing RGB checksum") from exc
    if claimed != checksum:
        raise ValueError(f"pixel checksum mismatch: stream says {claimed}, recomputed {checksum}")
    if next(it, None) is not None:
        raise ValueError("unexpected data after trailing checksum")
    return bytes(rgb), checksum


def decode(text, w, h):
    """Preserve the bootstrap verifier's public helper."""
    return validate_render(text, w, h)


def render(cmd, w, h, expected_rgb=None):
    with tempfile.TemporaryFile() as err:
        with subprocess.Popen(list(map(str, cmd)), stdout=subprocess.PIPE, stderr=err) as proc:
            try:
                rgb, checksum = validate_render(proc.stdout, w, h, expected_rgb)
                if proc.wait() != 0:
                    err.seek(0)
                    raise ValueError(f"renderer exit {proc.returncode}: {err.read(2000)!r}")
            except BaseException:
                if proc.poll() is None:
                    proc.kill()
                raise
    return rgb, checksum


def png(path, w, h, rgb):
    def chunk(k, v):
        return struct.pack(">I", len(v)) + k + v + struct.pack(">I", zlib.crc32(k + v) & 0xffffffff)
    data = b"".join(b"\0" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(data, 9)) + chunk(b"IEND", b""))


def round_orders(names, count):
    """Williams-style rows; every complete block puts each entry in every slot.

    Odd-sized blocks alternate forward/reverse, so directed carryover is also
    balanced over two complete blocks. Partial blocks are retained and recorded.
    """
    names = list(names)
    n = len(names)
    if not n or len(set(names)) != n or count < 0:
        raise ValueError("need unique nonempty configuration names and nonnegative round count")
    row = [0]
    for i in range(1, n):
        row.append((i + 1) // 2 if i % 2 else n - i // 2)
    rows = []
    for r in range(count):
        order = [names[(k + r) % n] for k in row]
        if n % 2 and (r // n) % 2:
            order.reverse()
        rows.append(order)
    return rows


def measure(commands, expected_checksum, runs, warmups=1, run=execute):
    """Return measured rounds only. Validate the checksum after every process."""
    keys = list(commands)
    expected = str(expected_checksum)
    def sample(name):
        t = time.perf_counter_ns()
        result = run(commands[name]).strip()
        ms = (time.perf_counter_ns() - t) / 1e6
        if result != expected:
            raise ValueError(f"{name}: checksum-only output {result!r} != {expected!r}")
        return ms
    for order in round_orders(keys, warmups):
        for name in order:
            sample(name)
    rounds = []
    for index, order in enumerate(round_orders(keys, runs)):
        rounds.append({"round": index + 1, "order": order, "ms": {name: sample(name) for name in order}})
    return rounds


def tool(argv, parser):
    parts = shlex.split(argv)
    if not parts or not shutil.which(parts[0]):
        parser.error(f"compiler unavailable: {argv!r}; set CC or RUSTC to an installed toolchain")
    return parts


def cpu_details():
    name = platform.processor() or "unknown"
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                name = line.partition(":")[2].strip()
                break
    except OSError:
        pass
    info = {"cpu_model": name, "machine": platform.machine(), "platform": platform.platform(),
            "python": platform.python_version(), "logical_cpus_reported": os.cpu_count()}
    if hasattr(os, "sched_getaffinity"):
        info["available_cpu_count"] = len(os.sched_getaffinity(0))
    try:
        info["cgroup_cpu_quota_period"] = Path("/sys/fs/cgroup/cpu.max").read_text().strip()
    except OSError:
        pass
    return info


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=360)
    p.add_argument("--runs", type=int, default=7, help="measured rounds (one run of every binary per round)")
    p.add_argument("--warmups", type=int, default=1, help="unmeasured checksum-only rounds after image verification")
    p.add_argument("--baseline", type=Path, help="optional older Niral source tree; fixed-input historical comparison")
    p.add_argument("--hardware-sqrt", action="store_true", help="use hardware sqrt in every implementation")
    p.add_argument("--without-rust", action="store_true", help="explicit Niral/C-only run, never reports Rust comparisons")
    p.add_argument("--skip-o0", action="store_true", help="skip the diagnostic, unoptimized Niral configuration")
    p.add_argument("--output", type=Path, default=ROOT / "run")
    args = p.parse_args()
    w, h = args.width, args.height
    if not (1 <= w <= 4096 and 1 <= h <= 4096 and args.runs >= 3 and args.warmups >= 0):
        p.error("dimensions must be 1..4096, --runs >=3 and --warmups >=0")
    if platform.system() != "Linux" or platform.machine().lower() not in ("x86_64", "amd64"):
        p.error("runtime-input comparison requires Linux x86-64/glibc (on Windows use x64 WSL2)")
    cc = tool(os.getenv("CC", "gcc"), p)
    rust = None if args.without_rust else tool(os.getenv("RUSTC", "rustc"), p)
    if args.baseline and not (args.baseline / "niral.py").is_file():
        p.error("--baseline must contain niral.py")
    argwh = [str(w), str(h)]
    optim = {"Niral_O3": "3"}
    if not args.skip_o0:
        optim["Niral_O0"] = "0"
    nflags = {key: ["-O", opt] for key, opt in optim.items()}
    cflags = ["-std=c11", "-O3", "-march=x86-64", "-ffp-contract=off", "-fno-fast-math"]
    clibs = []
    rflags = ["--edition=2021", "-C", "opt-level=3", "-C", "codegen-units=1", "-C", "target-cpu=x86-64"]
    if args.hardware_sqrt:
        cflags.extend(["-DNR_HW_SQRT", "-fno-math-errno"])
        clibs.append("-lm")
        rflags.extend(["--cfg", "nr_hw_sqrt"])
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    # Stage artifacts; never replace an earlier report on validation failure.
    with tempfile.TemporaryDirectory(prefix=".niral-bench-", dir=out) as tmp:
        d = Path(tmp).resolve()
        results = d / "export"
        results.mkdir()
        ast = results / "benchmark.nr"
        packed = results / "benchmark.nb"
        ast.write_text(source(args.hardware_sqrt) + RUNTIME_MAIN, encoding="utf-8")
        execute([sys.executable, COMP, "pack", ast, "-o", packed])
        cmds = {}
        img = {}
        compile_ms = {}
        sizes = {}
        def build(name, cmd, exe, params):
            t = time.perf_counter_ns()
            execute(cmd)
            compile_ms[name] = (time.perf_counter_ns() - t) / 1e6
            sizes[name] = exe.stat().st_size
            cmds[name] = [exe, *params]
            img[name] = [exe, *params, "pixels"]
        for name, opt in optim.items():
            exe = d / name
            build(name, [sys.executable, COMP, "build", packed, "-O", opt, "-o", exe], exe, argwh)
        exe = d / "c-scene"
        build("C_O3", [*cc, *cflags, C_SRC, "-o", exe, *clibs], exe, argwh)
        if rust:
            exe = d / "rust-scene"
            build("Rust_O3", [*rust, *rflags, RUST_SRC, "-o", exe], exe, argwh)
        if args.baseline:
            # Older scalar compilers did not have argc/argv; preserve their
            # historical dimensions/output specialization but label it separately.
            base = args.baseline.resolve() / "niral.py"
            old_name = "Niral_baseline_O3_fixed"
            for emit in (False, True):
                old_src = d / f"old-{int(emit)}.nr"
                old_exe = d / f"old-{int(emit)}"
                old_src.write_text(entry(w, h, emit, args.hardware_sqrt), encoding="utf-8")
                cmd = [sys.executable, base, "build", old_src, "-O", "3", "-o", old_exe]
                if emit:
                    execute(cmd)
                    img[old_name] = [old_exe]
                else:
                    build(old_name, cmd, old_exe, [])
        rgb, checksum = render(img["C_O3"], w, h)
        digest = hashlib.sha256(rgb).hexdigest()
        if (w, h) == (640, 360) and digest != REFERENCE_640_360:
            raise ValueError(f"640x360 C image differs from the historical golden RGB24: {digest}")
        for name in cmds:
            if name != "C_O3":
                try:
                    _, actual = render(img[name], w, h, rgb)
                    if actual != checksum:
                        raise ValueError("different trailing checksum")
                except ValueError as exc:
                    raise ValueError(f"{name} failed pixel verification: {exc}") from exc
        # Image output and timed output share a binary in every primary config;
        # always check checksum-only mode before starting warmups/timed rounds.
        for name, cmd in cmds.items():
            if execute(cmd).strip() != str(checksum):
                raise ValueError(f"{name}: checksum-only verification failed")
        rounds = measure(cmds, checksum, args.runs, args.warmups)
        by_name = {k: [row["ms"][k] for row in rounds] for k in cmds}
        med = {k: statistics.median(v) for k, v in by_name.items()}
        versions = {"Niral": "current checkout, Python-hosted direct x86-64 compiler", "CC": execute([*cc, "--version"]).splitlines()[0]}
        if rust:
            versions["rustc_verbose"] = execute([*rust, "-vV"]).strip()
        host = cpu_details()
        # One aggregate fingerprint per compiler source set; no absent git
        # history or use of machine-specific absolute paths for source identity.
        srcs = {"benchmark_harness": Path(__file__), "niral_scene": SRC, "c_scene": C_SRC, "niral_timed_entry": ast}
        if rust:
            srcs["rust_scene"] = RUST_SRC
        comp_files = sorted(x for x in COMP.parent.glob("*.py") if not x.name.startswith("bench"))
        fingerprints = {x.name: file_hash(x) for x in comp_files}
        ordered_results = {
            "schema": 2, "platform": host["platform"], "cpu": host["cpu_model"], "host": host,
            "workload": "four spheres and checker plane, shadows, specular light, fog, one reflection bounce",
            "sqrt_algorithm": "hardware" if args.hardware_sqrt else "scaled Newton",
            "width": w, "height": h, "pixels": w*h, "samples_per_pixel": 4, "primary_rays": 4*w*h,
            "threads": 1, "gpu": False, "timing_runs": args.runs, "warmup_rounds": args.warmups,
            "compiler_versions": versions, "c_compiler": versions["CC"],
            "compiler_flags": {**nflags, "C_O3": [*cflags, *clibs], **({"Rust_O3": rflags} if rust else {}),
                               **({"Niral_baseline_O3_fixed": ["-O", "3"]} if args.baseline else {})},
            "compiler_commands": {"C_O3": cc, **({"Rust_O3": rust} if rust else {})},
            "compiler_sources_sha256": fingerprints,
            "source_sha256": {k: file_hash(v) for k,v in srcs.items()},
            "source_bytes": {"Niral_text_with_entry": ast.stat().st_size, "Niral_packed_ast": packed.stat().st_size,
                             "C_source_with_main": C_SRC.stat().st_size,
                             **({"Rust_source_with_main": RUST_SRC.stat().st_size} if rust else {})},
            "exact_pixel_match": True, "pixels_compared": w*h,
            "verified_configurations": list(cmds),
            "baseline_exact_pixel_match": True if args.baseline else None,
            "rgb24_sha256": digest, "checksum_signed_i64": checksum,
            "historical_640x360_digest_checked": (w,h) == (640,360),
            "median_ms": med, "measurements_ms": by_name, "rounds": rounds,
            "min_ms": {k:min(v) for k,v in by_name.items()}, "max_ms": {k:max(v) for k,v in by_name.items()},
            "median_absolute_deviation_ms": {k:statistics.median(abs(t-med[k]) for t in v) for k,v in by_name.items()},
            "equivalent_frames_per_second": {k:1000/v for k,v in med.items()},
            "to_C_runtime_ratio": {k:v/med["C_O3"] for k,v in med.items() if k not in ("C_O3","Niral_baseline_O3_fixed")},
            "build_ms_single_run_including_startup": compile_ms, "executable_bytes": sizes,
            "optimizer_report": json.loads(execute([sys.executable, COMP, "opt-report", packed, "-O", "3"])),
            "measurement_scope": "Single-thread native render wall time including child process start, runtime CLI, checksum, one output line and exit; excludes compile, full RGB printing, validation and PNG encoding. Median build is not measured. All primary entries read dimensions and output mode at runtime. The optional historical baseline bakes them into separate binaries; not used in the Niral/Rust comparison. Source-byte figures are not token counts.",
        }
        if rust:
            paired = [row["ms"]["Niral_O3"] / row["ms"]["Rust_O3"] for row in rounds]
            ordered_results.update(niral_to_rust_elapsed_ratio=med["Niral_O3"]/med["Rust_O3"],
                                   paired_niral_to_rust_elapsed_ratios=paired,
                                   paired_niral_faster_rounds=sum(v < 1 for v in paired))
        png(results / "Niral-3D-Render.png", w, h, rgb)
        shutil.copyfile(cmds["Niral_O3"][0], results / "scene-benchmark-linux-x64")
        (results / "scene-benchmark-linux-x64").chmod(0o755)
        # The runtime CLI uses POSIX-only operations. Keep the original fixed
        # Windows artifact and the corresponding standalone source for clarity.
        win_src = results / "benchmark-windows-fixed.nr"
        win_src.write_text(entry(w, h, False, args.hardware_sqrt), encoding="utf-8")
        execute([sys.executable, COMP, "build", win_src, "--target", "windows-x64", "-O", "3",
                 "-o", results / "scene-benchmark-win-x64.exe"])
        report = json.dumps(ordered_results, indent=2) + "\n"
        (results / "benchmark-results.json").write_text(report, encoding="utf-8")
        for path in sorted(results.iterdir(), key=lambda path: path.name == "benchmark-results.json"):
            os.replace(path, out / path.name)
        print(report, end="")

if __name__ == "__main__":
    main()
