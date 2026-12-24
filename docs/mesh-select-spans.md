# Conditional selection and checked record spans

Two general native x64 code-generation changes were evaluated independently
and together on the unmodified indexed terrain rasterizer:

* A pure integer assignment of one compared operand to the other (the usual
  min/max/clamp idiom) can lower to a signed conditional move. It accepts only
  variable or integer-literal operands, with exactly one assignment in the
  true arm and an empty false arm. It never speculates a call, checked buffer
  read, division or other effect. It respects the existing register arithmetic
  opt-out. The terrain source yields ten such selections.
* Straight-line adjacent i64 loads of an unchanged handle and variable or
  literal starting offset can share a bounds check. The guard proves all
  offsets are in bounds without signed overflow. Widths are 3–15 words;
  a write to the base terminates that span. Uniform record widths share the
  precomputed length-minus-width bound for the whole read group. Other
  access patterns keep the old checks. Invalid handle and bounds diagnostics
  stay distinct; no buffer writes, calls or observable effects are reordered.
  The existing buffer range/inlining opt-outs still apply. The mesh source
  has three matched spans totaling nine projected vertex words.

These require no source edits, new syntax, unsafe accesses or packed-format
changes and apply to code outside this benchmark.

## Matched real-input results

All runs used the same Flight Helmet geometry (55,392 vertices, 94,722
triangles), the same 128-grid terrain, three 960×600 views, optimized Rust
and the same renderer source throughout. Each table row compares 36
interleaved samples with identical source and input. Values are median
whole-process milliseconds; percentage changes are the median paired
new/previous Niral ratio, not the ratio of two separate medians.

| Workload/run | Previous Niral | Both optimizations | Rust | Paired Niral change |
|---|---:|---:|---:|---:|
| Helmet CPU 8 | 40.75 | 37.87 | 30.46 | −5.13% |
| Helmet CPU 5 | 39.56 | 37.79 | 30.68 | −4.14% |
| Terrain CPU 8 | 17.77 | 17.67 | 14.73 | +0.85% |
| Terrain CPU 5 | 19.20 | 19.29 | 15.51 | −3.11% |

Rust remains faster on both workloads. On helmet the median same-round
Niral/Rust ratios are 1.230 and 1.238. Terrain did not show a consistent
improvement. The changes individually did not consistently improve both
inputs: span-only helmet −1.13%/+1.16%; select-only helmet −3.40%/−1.27%.
The combined result is measured rather than inferred from those changes.

[Combined primary](../benchmarks/real-world/mesh-select-spans-primary.json),
[repeat](../benchmarks/real-world/mesh-select-spans-repeat.json).
Independent controls: [spans primary](../benchmarks/real-world/mesh-spans-only-primary.json),
[repeat](../benchmarks/real-world/mesh-spans-only-repeat.json);
[selects primary](../benchmarks/real-world/mesh-selects-only-primary.json),
[repeat](../benchmarks/real-world/mesh-selects-only-repeat.json).

## Verification

Each variant matches all 1,728,000 packed depth/color samples for both
meshes, plus the reviewed 4×4 fixture and independent brute-force 624-sample
oracle. Every timed checksum matches. Added tests cover signed extrema and
249 pairs for min/max and clamps, equality, branch effects and traps, and
unaligned, exact-fit, short, negative, overflowing, invalid/freed-handle,
and variable/mutating offset cases for adjacent loads. Comparison with O0,
the C backend for selection, and disabled optimization flags exercises
reference behavior. Linux x64 execution tested; Windows runtime not tested.

```sh
# Use parent b30ed1010a739d1dffdac0c299e84a28c9765352 as reference checkout.
# Acquire Flight Helmet using benchmarks/real-world/README.md.
taskset -c 0 python3 benchmarks/real-world/bench_mesh.py /tmp/niral-real-input \
  --reference-root /path/to/parent-checkout --compiler-only --runs 36 \
  --output /tmp/mesh-select-spans.json
```

The compiler-only option requires byte-identical rasterizer sources and uses
one Rust build, avoiding duplicate measurements of identical variants.
