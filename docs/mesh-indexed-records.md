# Checked indexed record maps: vertex projection improves, whole rendering is mixed

**Decision: opt in, not a new default.** On the same renderer source, an experimental Linux x64 compiler option reduced the vertex-projection time by **26–28%** on the Khronos Flight Helmet and generated terrain. It did not reliably reduce total rendering time, and it did not speed up the triangle-drawing phase. The ordinary renderer generated without the option is byte-identical to the previous compiler's.

## What Rust does differently

In [the matched Rust renderer](../benchmarks/terrain/terrain.rs), `projected.iter_mut().enumerate()` yields each destination `[i64; 3]` directly. Inspecting the optimized x86-64 assembly (`rustc 1.100.1`, LLVM 23.1.5, generic x86-64, optimization level 3) showed that the destination is written as a record, without three separate dynamic handle lookups. In [the Niral renderer](../benchmarks/terrain/terrain.nr), function 7 reads three checked fields from one buffer and writes three fields to another, all positioned by the same `i * 24`. The old implementation repeatedly paid for this metadata inside the loop. Niral did not acquire Rust ownership or static borrowing; this experiment *proves bounds at run time* for a narrow, common loop shape.

## What the compiler proves

`--prove-indexed-records` recognizes an integer index increasing by one, a stable upper limit, an initial `position = index * constantStride`, and fields at fixed offsets in one or two stable handles. It checks the start, last record and largest accessed field in each buffer before selecting a fast path. A zero-trip loop never probes a handle. The arithmetic guard bounds the limit by the runtime's maximum buffer size and the stride by 512, so it cannot wrap. Fields may be unaligned; their full byte widths must fit the buffer. A failed guard selects the original checked loop, not a premature trap.

Only validated *bases* are cached. Contents are still read and written in source order, even when handles alias. Byte value checks remain in place. Unrecognized accesses, handle/position mutation, nested loops, allocation, resizing, nonterminating helper calls and printing prevent selection. A syntactically terminal literal exit can still run in its original branch. There is no public unchecked buffer operation, new syntax, packed-format change or runtime ABI change.

## Measurements

Baseline: `e481092798d57f7416e0ea56342362fb29cc21c5`. For each dataset and logical CPU, 36 interleaved rounds on one pinned core. The marked in-process harness also discards six warmups. The ordinary runs include process creation, input reads, projection, triangle drawing and checksum. The reduction in percent is the median of round-by-round ratios; it is not the ratio of the two medians.

| Workload | Logical CPU | Projection median, before → flag (ms) | Paired change | Triangle phase change | Whole program change |
| --- | ---: | ---: | ---: | ---: | ---: |
| Flight Helmet | 8 | 1.505 → 1.108 | −28.1% | +0.3% | −1.1% |
| Flight Helmet | 5 | 1.510 → 1.105 | −26.1% | +0.6% | +0.8% |
| Terrain | 8 | 0.436 → 0.324 | −27.8% | −0.9% | +1.1% |
| Terrain | 5 | 0.476 → 0.331 | −27.9% | −0.4% | +5.5% |

Negative means less time. The gain is about 0.40 ms per helmet render and 0.11–0.15 ms for terrain across three camera views. Triangle drawing still dominates. Full-process results are noisy and do not justify enabling this by default or claiming Niral is faster than Rust.

Both 960×600 meshes had **1,728,000 color/depth words** checked per workload against optimized Rust, byte for byte. Independent controls also matched: a hand-reviewed 16-sample output plus 624- and 11,520-sample brute-force raster oracles. Four new differential tests cover aliased and independent handles, byte/word/float fields, early termination, invalid and short buffers, negative/huge starts, trap precedence and rejected shapes. **157 tests passed**; native stage 1 reproduced the shipped 79,227-byte compiler from source and packed AST.

Raw: [ordinary CPU 8](../benchmarks/real-world/mesh-record-project-primary.json), [ordinary CPU 5](../benchmarks/real-world/mesh-record-project-repeat.json), [phases CPU 8](../benchmarks/real-world/mesh-record-project-phases-primary.json), [phases CPU 5](../benchmarks/real-world/mesh-record-project-phases-repeat.json). These reports measured the implementation before the CLI gate was added. The [native-image comparison](../benchmarks/real-world/mesh-record-code-identity.json) verifies the final flag-on images match the measured ones, and the final defaults match the untouched baseline for *both* marked and ordinary builds.

## Reproduce

Use the immutable [Flight Helmet fixture preparation](../benchmarks/real-world/README.md) and an unmodified checkout at the baseline commit.

```sh
python3 niral.py opt-report benchmarks/terrain/terrain.nr --prove-indexed-records
python3 niral.py build benchmarks/terrain/terrain.nr -O 3 --prove-indexed-records -o /tmp/niral-mesh
for cpu in 8 5; do
  taskset -c "$cpu" python3 benchmarks/real-world/bench_mesh.py "$FIXTURES" \
    --reference-root "$BASELINE" --compiler-only --prove-indexed-records --runs 36 --output "ordinary-$cpu.json"
  taskset -c "$cpu" python3 benchmarks/real-world/profile_compiler_pair.py "$FIXTURES" \
    --reference-root "$BASELINE" --prove-indexed-records --runs 36 --output "phases-$cpu.json"
done
python3 -m unittest discover -s tests -q
python3 bootstrap/verify_stage1.py
```

## Triangle experiments not included in the compiler

Two reduced-instruction candidates made the triangle phase *slower* in 24-round pilots: one replacing a short-circuit lexicographic comparison with conditional moves, and one forwarding min/max accumulators through conditional moves. A third prototype loaded adjacent face indices and color under a proof that intervening calls cannot move/free the buffer; the contents were re-read each iteration. A [single-core, 24-round pilot](../benchmarks/real-world/mesh-record-prefix-pilot.json) measured the projected-plus-face candidate against the baseline: paired triangle times were 1.6% lower on helmet and 1.9% lower on terrain. That small difference is **not repeat-confirmed or independently attributable**, so no face-prefix code ships.
