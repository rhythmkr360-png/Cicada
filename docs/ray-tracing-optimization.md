# Faster ray tracing with the same image

The [optimized Niral ray tracer](../benchmarks/3d/scene/scene-fast.nr) keeps the original scene, four subpixel rays per pixel, lighting, integer color precision, fog, shadows, and reflection bounce.

- **Share camera projection work.** The two vertical components are computed once per image row. The two horizontal components are reused across that pixel's four samples.
- **Reuse squared ray length.** The four sphere tests and the specular term share the same calculation.
- **Don't solve for a distance when a shadow only needs yes/no.** Conservative bounds allow a quick decision for clear cases. Ambiguous cases still use the original intersection math and distance cutoffs.

The original [Niral vs Rust vs C comparison](benchmark-3d.md) is unchanged. The optimization changes the renderer, not the Niral language or compiler, and this experiment compares the old and new renderer on the **same** compiler. A future comparison of the optimized algorithm across languages should use the same shortcuts in all implementations.

## Reproduction

From the repository root on Linux x86-64/glibc:

```sh
python3 benchmarks/3d/compare_renderer.py --runs 20
python3 benchmarks/3d/compare_renderer.py --runs 20 --hardware-sqrt
python3 benchmarks/3d/compare_renderer.py --runs 20 --width 1280 --height 720
python3 benchmarks/3d/compare_renderer.py --runs 20 --width 1280 --height 720 --hardware-sqrt
```

Before timing, both executables must emit byte-identical RGB images. The 640×360 runs also check the original historical digest. In each recorded round the render includes process startup, argument parsing, ray tracing, one checksum printed and exit. Builds, full image output, and validation are out of the timed interval.

## Results

Single pinned logical CPU on an AMD EPYC 9V74, two warm-up rounds and 20 measured pairs. Reverse order alternates every round. All images matched exactly.

| Resolution | Square root | Old median (ms) | New median (ms) | Less elapsed | Faster rounds | Raw data |
|---|---|---:|---:|---:|---:|---|
| 640×360 | scaled Newton | 141.90 | 135.99 | 4.2% | 19/20 | [JSON](../benchmarks/3d/results/renderer-640x360-newton.json) |
| 640×360 | hardware | 98.02 | 88.31 | 9.9% | 19/20 | [JSON](../benchmarks/3d/results/renderer-640x360-hardware.json) |
| 1280×720 | scaled Newton | 506.68 | 475.92 | 6.1% | 19/20 | [JSON](../benchmarks/3d/results/renderer-1280x720-newton.json) |
| 1280×720 | hardware | 366.74 | 334.20 | 8.9% | 18/20 | [JSON](../benchmarks/3d/results/renderer-1280x720-hardware.json) |
