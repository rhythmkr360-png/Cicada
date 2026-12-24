# Faster checked CPU rasterization

The [real-data suite](../benchmarks/real-world/README.md) identified the
94,722-triangle Flight Helmet as the largest wall-clock gap among its three
cases. This change attacks repeated triangle setup and buffer lookups without
approximating color, coverage or depth.

## Changes

- **Checked vertex reads.** A straight-line group of at least three integer
  byte/word reads from one unchanged buffer shares its base/length lookup.
  Offset expressions can use only literals, locals and pure wrapping
  arithmetic. A call, store, unrelated statement or write to the handle
  ends the group. Each access still checks its full width and the failure
  order is unchanged. The Linux x64 `-O3` pass respects the existing
  `--no-inline-buffers` and `--no-hoist-buffer-ranges` switches.
- **Coverage setup.** Both Niral and Rust compute each edge delta once.
  A bias of minus one on non-top-left integer edges converts the coverage
  condition to three nonnegative comparisons. Depth interpolation uses the
  original unbiased edge values. A bounding box with one candidate pixel
  skips the row/column loop setup. The general edge approach is described in
  [Fabian Giesen's rasterizer notes](https://fgiesen.wordpress.com/2013/02/10/optimizing-the-basic-rasterizer/).
- **Depth.** Projected depths are positive under the existing input limits.
  For an in-triangle sample with numerator `n`, positive area `a`, and current
  integer depth `d`, `floor(n/a) < d` is exactly `n < d*a`. The latter test
  avoids division for rejected samples and still preserves the first face
  at equal depth. The projected depth range is 24,576–106,496; coordinate,
  edge and product bounds fit signed 64 bits. Only successful writes compute
  the divided depth.

## Verification and timings

All six binaries match the old Rust renderer on every RGB/depth sample for
both 960×600 three-view inputs (1,728,000 samples each). Each binary also
passes the independent hand-worked 4×4 fixture and a second 624-sample
brute-force Python oracle covering both windings, degenerate and overlapping
triangles, and depth ties. The old and new Rust renders are checked separately.
No GPU is involved; textures and glTF decoding are outside the timed scope.

Comparison baseline: historical revision `c754597` (not present in this public snapshot).
The default Niral compiler is used, with no experimental division flag. The
new Rust column includes the same rasterizer algorithm changes. Time includes
startup, reading the same file, projection, rasterization and checksum. The
paired change is measured against the previous Niral in the same round,
rather than across different host loads.

| Workload / run | Previous Niral | New Niral | Previous Rust | New Rust | Paired Niral reduction |
|---|---:|---:|---:|---:|---:|
| Helmet, [primary](../benchmarks/real-world/mesh-opt-primary.json) | 59.47 ms | 52.95 ms | 42.29 ms | 39.11 ms | 12.5% |
| Terrain, [primary](../benchmarks/real-world/mesh-opt-primary.json) | 25.93 ms | 24.04 ms | 20.72 ms | 19.21 ms | 7.5% |
| Helmet, [repeat](../benchmarks/real-world/mesh-opt-repeat.json) | 59.46 ms | 52.37 ms | 42.35 ms | 38.89 ms | 11.5% |
| Terrain, [repeat](../benchmarks/real-world/mesh-opt-repeat.json) | 26.58 ms | 23.70 ms | 20.75 ms | 18.95 ms | 10.3% |

The isolated compiler-only and raster-only variants are in the receipts.
The combination is what produced the repeatable larger gain; Rust still leads
with the same source-level shortcuts. Timings are not additive with earlier
benchmark runs.

```sh
# Obtain the Flight Helmet inputs using benchmarks/real-world/README.md.
taskset -c 0 python3 benchmarks/real-world/bench_mesh.py /tmp/niral-real-input \
  --reference-root PREVIOUS_CHECKOUT --runs 36 --output /tmp/mesh-opt.json
```
