# Faster checked integer reductions, and what they changed in the mesh benchmark

A frame's final verification checksum is a loop of the form `acc = acc * 31 + word`. The new compiler handles this as a **general wrapping integer reduction over checked records**, not as a renderer special case. It speeds up checksum verification on the two tested scenes; it does **not** speed up triangle drawing on these measurements.

## The idea from Rust, and the change in Niral

We inspected the optimized assembly of [the Rust renderer](../benchmarks/terrain/terrain.rs), compiled with rustc 1.100.1 / LLVM 23.1.5. It unrolls the checksum four times and uses memory operands for the four consecutive values. The shift/subtract implementation of multiplication by 31 and each accumulation still depend on the previous accumulation. The old Niral binary issued one multiply per sample and wrote the partial result to the stack and loaded it again before adding the sample.

Niral now breaks the dependency across adjacent samples. For `a = a*k + v` and four inputs, four independent integer accumulators advance with multiplier `k⁴`. They are initialized to `[0, 0, 0, original_seed]`. Each consumes one position in each four-record group. After the bulk loop, the compiler combines their results as `((lane0*k + lane1)*k + lane2)*k + lane3`, then executes up to three remaining records in order. The same identity works for subtraction by subtracting each input from its lane. All of this arithmetic is modulo 2⁶⁴, matching Niral i64 arithmetic exactly. Do not use this reassociation for floating point.

The compiler requires a prior bounds-checked span, a constant multiplier, one pure wrapping assignment and exactly one checked byte or word read. It supports nonzero seeds, member displacements, distinct counters and offsets, and the existing permitted strides. Unsupported cases retain normal code; the original guard and checked fallback still handle partial, oversized and invalid ranges. Each bulk load is within four **complete** records. Stores, calls, intermediate prints and conditional side effects cannot match. The lane registers and temporary factor/index registers are private to this call-free pattern. No source, ABI, renderer, or bootstrap changes are required.

## End-to-end measurements

Compared the candidate to historical revision `a6f3909` (not present in this public snapshot), with identical Niral/Rust renderer sources. Each row is 36 interleaved rounds on Linux x86-64, including startup, file read, projection, rasterization and checksum. Percent change is the median of same-round candidate/previous Niral time ratios, **not** the ratio of independent medians.

| Input | CPU | Previous Niral (ms) | Candidate (ms) | Rust (ms) | Paired change |
|---|---:|---:|---:|---:|---:|
| Flight Helmet | 8 | 35.68 | 33.99 | 32.35 | −5.68% |
| Flight Helmet | 5 | 33.72 | 32.98 | 30.64 | −1.36% |
| Terrain | 8 | 16.61 | 14.82 | 14.59 | −12.02% |
| Terrain | 5 | 16.05 | 15.19 | 14.30 | −6.43% |

Rust is still faster. Every variant matched all 1,728,000 packed color/depth samples per scene, the hand-checked 16-sample case and the 624- and 11,520-sample brute-force fixtures. Each timed run's checksum was checked. [Primary raw timings](../benchmarks/real-world/mesh-affine-fold-primary.json) and [repeat](../benchmarks/real-world/mesh-affine-fold-repeat.json) include compiler, source and fixture fingerprints.

## Does this help drawing?

Not detectably in this pass. A separate [matched in-process phase driver](../benchmarks/real-world/profile_compiler_pair.py) builds both compilers' renderers from the same marked source, verifies their outputs against uninstrumented Rust, and times 36 interleaved rounds after six warmups.

| Input | CPU | Prior → new checksum medians (ms) | Paired checksum time saved | Paired triangle-pass change |
|---|---:|---:|---:|---:|
| Flight Helmet | 8 | 2.95 → 1.49 | 1.40 ms | +0.08% |
| Flight Helmet | 5 | 2.95 → 1.58 | 1.24 ms | −0.48% |
| Terrain | 8 | 2.64 → 1.12 | 1.55 ms | −0.70% |
| Terrain | 5 | 2.78 → 1.39 | 1.40 ms | +0.08% |

The paired checksum times fell **43–58%**; triangle-pass changes were small and mixed. The instrumented numbers cannot be subtracted from the uninstrumented timings. See the [primary](../benchmarks/real-world/mesh-affine-phases-primary.json) and [repeat](../benchmarks/real-world/mesh-affine-phases-repeat.json) phase receipts. A separate 24-round exploratory test of reusing outer-loop handle metadata did not improve either ordinary elapsed median (helmet 33.06→33.28 ms, terrain 15.25→16.22 ms); it was not included.

[The new regression tests](../tests/test_buffer_reductions.py) check 340 input-length/factor combinations against an independent integer recurrence, plus skipped invalid handles, word alignment, wraparound, partial tails/traps, both kinds of counter, signed subtraction, mutation and intermediate observation. Native opt-out/unoptimized and available C backends are checked too.

```sh
# Download the two pinned assets as described in benchmarks/real-world/README.md.
# Use an unmodified checkout of a6f3909 at /path/to/previous.
rustc --edition=2021 -C opt-level=3 -C codegen-units=1 -C target-cpu=x86-64 \
  -C llvm-args=--x86-asm-syntax=intel --emit=asm benchmarks/terrain/terrain.rs -o /tmp/terrain-rust.s
for cpu in 8 5; do
  taskset -c "$cpu" python3 benchmarks/real-world/bench_mesh.py /tmp/niral-real-input \
    --reference-root /path/to/previous --compiler-only --runs 36 --output "/tmp/end-$cpu.json"
  taskset -c "$cpu" python3 benchmarks/real-world/profile_compiler_pair.py /tmp/niral-real-input \
    --reference-root /path/to/previous --runs 36 --output "/tmp/phases-$cpu.json"
done
python3 -m unittest discover -s tests -q
python3 bootstrap/verify_stage1.py
```
