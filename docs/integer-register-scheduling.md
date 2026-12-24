# Schedule pure integer arithmetic in registers

Niral's optimizing x64 backend at `-O3` now keeps more pure wrapping integer
arithmetic in registers. It can use direct register or memory operands, update
eligible slots in place, and issue comparisons without moving both operands
through scratch registers. It still spills when its scratch registers are full.
Expressions with calls, casts, division, or runtime effects retain their existing
evaluation order and checks. This introduces no new CPU feature, syntax, packed
representation, or ABI. `--no-register-arithmetic` restores the preceding
scheduling while keeping all other optimizations.

```sh
python3 niral.py opt-report benchmarks/terrain/terrain.nr
python3 niral.py opt-report benchmarks/terrain/terrain.nr --no-register-arithmetic
python3 benchmarks/terrain/bench_terrain.py --compare-register-arithmetic --runs 24
```

## Terrain

Single pinned logical CPU (AMD EPYC 9V74), 24 interleaved rounds per capture.
Both Niral executables used the same source and flags apart from the new
pass. All color and depth samples matched Rust before timing. A sample
covers three camera views. The percent column is one minus the median of
the per-round candidate/baseline time ratios; the time columns are each
configuration's overall median, so the two statistics need not agree exactly.

| View size | Seed | Classic Niral ms | Scheduled Niral ms | Rust ms | Paired reduction | Faster rounds | Raw data |
|---|---:|---:|---:|---:|---:|---:|---:|
| 640×400 | 20261221 | 13.47 | 12.62 | 9.67 | 5.6% | 16/24 | [JSON](../benchmarks/terrain/results-register-arithmetic/640x400-s20261221.json) |
| 960×600 | 20261221 | 22.44 | 20.05 | 16.30 | 5.4% | 15/24 | [JSON](../benchmarks/terrain/results-register-arithmetic/960x600-s20261221.json) |
| 640×400 | 17 | 13.03 | 12.59 | 9.19 | 2.3% | 13/24 | [JSON](../benchmarks/terrain/results-register-arithmetic/640x400-s17.json) |

The terrain executable remained 17,576 bytes. Separate 640×360 ray-tracing
checks matched the reference pixels in both square-root modes; timings were
mixed and do not establish a ray-tracing speedup.
This is not a general Rust performance claim.
