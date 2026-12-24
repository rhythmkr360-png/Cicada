# Triangle controls and one-branch coverage tests

## Where the remaining cost lies

Previous phase timing showed a large triangle-pass gap but could not
distinguish input validation from setup and coverage. A new diagnostic
generates three disposable renderer variants for each language:

- **Validate:** decode and validate the original face records in the same
  view-major order, accumulating their index/color values.
- **Setup:** validate, gather projected vertices, normalize winding,
  calculate clipped bounds, starting biased edges and depth; accumulate
  a diagnostic sum and return before coverage/depth writes.
- **Full:** the original renderer, with only phase-clock instrumentation.

Both controls retain projection; Rust validation-only uses a black-box
reference to the projected array to prevent its intentional elimination.
Each control writes one diagnostic sum after all views, not a pixel image.
Independent Python calculations match these sums; full render output
matches unmodified Rust and the independent small pixel oracle. Each
variant also rejects five malformed triangle records. Every timed checksum
matches. These controls are not additive timings: changing what a loop
returns changes optimizer opportunities, register pressure and cache
behavior.

32 interleaved rounds after six warmups, real Flight Helmet geometry
(94,722 faces) and 128-grid terrain, three 960×600 views. Median *paired*
Niral-minus-Rust triangle time in milliseconds:

| Workload | Validation only | Through setup | Full |
|---|---:|---:|---:|
| Helmet CPU 8 | +0.71 | +3.22 | +7.02 |
| Helmet CPU 5 | +0.65 | +3.22 | +7.48 |
| Terrain CPU 8 | +0.25 | +1.13 | +2.59 |
| Terrain CPU 5 | +0.22 | +1.20 | +2.98 |

The face-record validation cost is not the bulk of the gap. Setup is
material, and full coverage/depth handling leaves a larger difference.
Do not subtract these rows to claim exact pixel cost.

[Primary control measurements](../benchmarks/real-world/mesh-triangle-controls-primary.json)
and [repeat](../benchmarks/real-world/mesh-triangle-controls-repeat.json)
use parent compiler da9b4d0150b1f30ec79e3958d2a95c3deb15c5f8. Copy the
diagnostic driver into a checkout of that parent for a matching reproduction.

## Native improvement

In the checked renderer the coverage test requires three signed edge
values to be nonnegative. Niral previously emitted three comparisons
and conditional branches. The register scheduling pass can now combine
a homogeneous conjunction of three or more nonnegative signed i64 locals
(or a disjunction of negative locals) using ordinary x64 OR instructions
and one sign-bit branch. For two's-complement values, the OR has its sign
bit set exactly when at least one operand is negative.

Only pure variable-versus-zero tests participate; no effectful call,
checked load, division, mixed predicate, or other condition is speculated.
The pass respects the register scheduling opt-out. There are three folded
chains totaling nine comparison tests in the optimized terrain program;
there are no syntax, file format or renderer source changes.

Same-source uninstrumented compiler-only measurements use 36 interleaved
rounds each, previous vs candidate Niral and one optimized Rust binary.
The paired change is the median new/old time ratio.

| Case | Previous Niral ms | New Niral ms | Rust ms | Paired change |
|---|---:|---:|---:|---:|
| Helmet, CPU 1 | 37.24 | 35.54 | 29.64 | −5.34% |
| Helmet, CPU 1 repeat | 38.41 | 36.42 | 29.92 | −5.93% |
| Helmet, CPU 8 repeat | 48.36 | 43.19 | 34.89 | −7.85% |
| Terrain, CPU 1 | 16.80 | 17.01 | 14.26 | −0.51% |
| Terrain, CPU 1 repeat | 17.40 | 16.80 | 13.79 | −2.47% |
| Terrain, CPU 8 repeat | 19.25 | 19.28 | 16.29 | −2.45% |

Absolute timings vary with host conditions; compare same-round ratios,
not medians across runs. Rust still leads. On helmet the measured median
same-round Niral/Rust ratio is 1.20–1.24 (not a language-wide ranking).
This is a single-threaded CPU kernel; no GPU or full texture engine.

[Primary](../benchmarks/real-world/mesh-sign-fold-primary.json),
[repeat](../benchmarks/real-world/mesh-sign-fold-repeat.json),
[second CPU](../benchmarks/real-world/mesh-sign-fold-third.json).

All 1,728,000 color/depth samples match for each real fixture and each
variant, along with both small oracle fixtures. New regression tests
compare all 125 triples from five signed values including INT64_MIN,
INT64_MAX and zero, positive and negative branch destinations, reversed
operand order and skipped trapping/effectful RHS against O0, disabled
register scheduling and C. Linux x64 tested; Windows execution not tested.

```sh
# Acquire inputs using benchmarks/real-world/README.md.
taskset -c 0 python3 benchmarks/real-world/profile_triangle_controls.py \
  /tmp/niral-real-input --runs 32 --output /tmp/triangle-controls.json
taskset -c 0 python3 benchmarks/real-world/bench_mesh.py /tmp/niral-real-input \
  --reference-root /path/to/parent-checkout --compiler-only --runs 36 \
  --output /tmp/sign-fold.json
```
