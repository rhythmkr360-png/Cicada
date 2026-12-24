# Indexed terrain: CPU rasterization

This is a second 3D workload, not another setting of the sphere ray tracer. It transforms
a shared indexed heightmap mesh, visits triangle bounding boxes, uses the top-left edge
rule for raster coverage, interpolates depth, and writes a z-buffer. The default workload is
**16,641 vertices, 32,768 triangles, three 640×400 camera views**. Material colors are
prepared when generating the mesh; the timed executables both render from that same mesh.
This is an orthographic, single-threaded CPU renderer, not a GPU or general-purpose game benchmark.

From the repository root on Linux x86-64 with glibc, Python 3.10+ and Rust installed:

```sh
python3 benchmarks/terrain/bench_terrain.py
python3 benchmarks/terrain/bench_terrain.py --grid 32 --width 160 --height 100 --runs 3
```

Set `RUSTC=/path/to/rustc` to choose the Rust toolchain. The output directory defaults to
`benchmarks/3d/run/terrain`. It contains the raw timings, compiler settings, input and framebuffer
digests, and RGB and depth previews for all three views. Lower time is better; the ratio is
Niral time divided by Rust time.

The same binaries first pass a hand-worked 4×4 check for shared edges, reverse winding, clipped
triangles, depth ordering and degeneracy. The large render then compares every packed color/depth
pixel, including background. A mismatch stops the benchmark before timing. The timer includes
process startup, reading the shared binary mesh, projection, rasterization and a framebuffer checksum.
It excludes compilation, input generation, framebuffer file writing, PNG encoding and validation.
Rust uses opt-level 3 with one codegen unit and baseline x86-64, and remains bounds-checked.
Niral uses the optimizing compiler at `-O 3`, not the unoptimized native stage 1.

## Input and output

Input is signed little-endian 64-bit words: magic `0x54455252`, width, height,
vertex count, triangle count, view count; then vertex triples `x, elevation, z`, triangle
records `a, b, c, RGB24` and camera pairs `cos, sin` in Q8. Coordinates are in 1/16 pixel
world units. For each vertex:

- Rotate horizontally: `rx=(x*cos-z*sin)/256`, `rz=(x*sin+z*cos)/256`.
- Project to `(8*width+rx, 8*height+3*rz/5-elevation)`.
- Depth is `65536+2*rz-elevation`; smaller is nearer.
- Truncate all signed integer divisions toward zero. Sample pixel centers `16*x+8, 16*y+8`.
  Interpolate depth from the integer barycentric edge functions. On equal depth, the earlier
  triangle wins.

The optional output path contains a raw signed i64 framebuffer, views then rows then columns:
zero is clear; otherwise each word is `depth*2^24 + RGB24`. Both binaries report one signed,
wrapping i64 checksum even without an output path.

## What this exercises in Niral

The workload needs no syntax or packed-format change. It uses the existing checked buffer
runtime for packed vertices, projected points and the framebuffer. Tight loops must currently
express offsets and layouts manually. General optimization of checked loads and stores
is worth profiling before changing the language. Typed arrays or records could make this code
easier to use and give the compiler stronger alias/bounds information, but this benchmark
alone cannot establish their performance gain.

## Measured baseline

On one pinned logical CPU of an AMD EPYC 9V74, over 12 alternating-order pairs: **19.46 ms Niral -O3 vs 9.83 ms Rust -O3** for all three views together. All 768,000 color/depth samples matched. This is about 2× elapsed time for Niral on this single implementation, not a general language speed ratio. See [raw timings and toolchain settings](results-amd-epyc.json).

The earlier baseline above predates [checked-buffer inlining](../../docs/checked-buffer-inlining.md). Use `--compare-buffer-inlining` to compare both Niral modes and Rust in one run.

Use `--compare-buffer-ranges` for an isolated comparison of the later [row-range optimization](../../docs/checked-buffer-ranges.md) against inlining alone.

Use `--compare-register-arithmetic` to verify the later [integer scheduling pass](../../docs/integer-register-scheduling.md) against its opt-out, or `--reference-niral path/to/niral.py` to compare another compiler checkout using the same input and timing protocol.
