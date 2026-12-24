# Native parallel independent records

Niral's direct optimizing compiler can now distribute proved independent records across CPU cores **without an NN-specific opcode**. This is opt-in on Linux x86-64/glibc 2.34+:

```sh
python3 niral.py build benchmarks/parallel-inference/records.nr -O3 --batch-workers 8 -o /tmp/infer
python3 niral.py opt-report benchmarks/parallel-inference/records.nr --batch-workers 8
# Look for parallel_record_functions. 8 is a ceiling including the caller, not 8 extra threads.
```

Set the ceiling to the cores available to your process; this flag does not discover CPU quotas or affinity restrictions. The normal compiler still uses one thread for these loops. File format, numeric semantics and the existing integer maps do not change. This is **not** automatic parallelization of arbitrary programs, an ML runtime, or GPU acceleration.

## What the proof and runtime do

1. Preserve eligible record functions rather than inline the dispatch boundary into callers. Recognize an outer loop over records with one or more fixed-size ordered dot-product projections. Every access must be a checked binary64 load or store in an affine, nonnegative index range. A mutable handle must have one record stride, with *every* byte read/written for that record inside that exclusive stride. Unknown effects, indirect indices and shared mutable scratch do not qualify.
2. At runtime, check the entire input/output extents and guard against mutable aliases. Read-only buffers may alias. Invalid handles, short buffers, problematic counts and unmasked floating traps branch to the original serial code **before any parallel work**, preserving the program's effects and first fault. No packed reassociation, FMA substitution or approximate math.
3. Emit the original optimized serial loop plus a range form of that same function. Both keep Niral's single-core row tiling. Submit ranges to a reusable semaphore/pthread team, joining the job before returning. Every range inherits the submitter's MXCSR, including rounding, DAZ/FTZ and prior flags. Collect flags once per range, preserve the caller's flags, and restore the worker environment. No user thread API or shared buffer mutation is exposed.
4. Stay serial for small jobs. Automatic grain is a power of two based on roughly 262,144 ordered products per participant; use up to `min(max_workers, records / grain)`. A moderate first job stays serial rather than provisioning immediately. A large first job may create the team; failed creates repartition across successful helpers plus the caller. Very large partitions reuse the pool's existing atomic tile queue.

For measurement only, `--batch-min-records 1` forces team dispatch for counts of at least two and bypasses the work estimate (it still guards safety). A positive custom threshold does the same above that count. For the tested network, adaptive chooses one participant at 1/16, two at 64 and up to eight at 256/1,024; at 64/256 the first eligible call in a fresh process stays serial.

## What changed in the neural program

Same 128-input → 64 ReLU → 8-score, strict float64 network, weights and output contract. The original uses a **single shared 512-byte hidden scratch buffer**; the compiler correctly leaves that source serial. The parallel-friendly example gives each record an exclusive 512-byte hidden slab (512 KiB total at 1,024 records). The hidden buffer is explicit, not a hidden change to Niral memory semantics. We timed both the original and the new layout on one core as controls. The matrix example requires **no input-source changes**; it already writes each result row independently.

## Native scaling: 1 / 2 / 4 / 8 cores

AMD EPYC 9V74 guest; 18 interleaved measured rounds on each of two ordered CPU masks, one warmup round discarded. The same optimized Niral compiler at baseline `dc60abb8`, not the old scalar dot, is the serial comparator. Below are median **warm µs per full batch**, showing the two runs' range (rounded). “Forced” includes dispatch/join per call.

| Predictions | Original serial | Private-layout serial | Forced 2 | Forced 4 | Forced 8 | Adaptive ≤8 |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1.4–1.5 | 1.5 | 1.5 | 1.5 | 1.5 | 1.5 |
| 16 | 23.1–23.6 | 23.2–23.3 | 25.5–27.4 | 29.3–34.4 | 56.0–58.5 | 23.2–23.3 |
| 64 | 96.4–96.5 | 95.9–98.1 | 61.7–61.9 | 67.8–71.5 | 84.2–87.9 | 64.9–67.2 |
| 256 | 398–401 | 400–404 | 215–216 | 215–216 | 148–198 | 202–217 |
| 1,024 | 1,883–1,906 | 1,876–1,882 | 936–941 | 848–865 | 475–521 | **491–497** |

At 1,024 the paired median speedup was **3.83× / 3.93×**, about **2.06–2.09 million predictions/s** for this warmed network on this guest. Speedup is not linear; scheduler placement and the memory system matter. At 16, eight workers are *slower* than one. The two masks use eight distinct guest-visible cores each; they overlap and are not two separate machines. These measurements do not predict phone performance. The single-prediction amortized number is not a new single-core optimization.

**Startup and end-to-end:** At 1,024 the first adaptive batch took **0.84–0.93 ms** vs **1.85 ms** original; the subsequent call took ~0.51–0.53 ms. Fourteen total passes including process launch, input loading, scratch allocation, output and shutdown took **10.18–10.73 ms** vs **29.31–29.47 ms** original. At 64, adaptive's first call was ~114 µs (still serial), second ~155 µs (pool provisioning), then ~65–67 µs. Forced eight's first call took **291–321 µs**. Whole-process at 64: adaptive **2.71–2.88 ms** vs **3.06–3.12 ms** original. Whole-process timings include Python's child-launch and affinity setup; do not divide those by one prediction.

The [primary](../benchmarks/parallel-inference/primary.json) and [repeat](../benchmarks/parallel-inference/repeat.json) measurements include per-trial cold, second-call, amortized warm (following 12 passes), and full elapsed time. Every timed process's output bytes are checked against independent integer arithmetic, e.g. all 8,192 scores at 1,024 inputs. The [initial exploratory pilot](../benchmarks/parallel-inference/shard-pilot.json) used separately pinned **processes** communicating by pipes; it helped pick the batch size sweep and is not the threaded result.

## Matched eight-participant language controls

The [matched comparison](../benchmarks/parallel-inference/languages.json) and its [reverse-mask repeat](../benchmarks/parallel-inference/languages-repeat.json) use the earlier strict hand-tiled C++ and Rust arithmetic, with the same separate persistent semaphore/thread benchmark host for those two languages. Niral uses its actual native pool. At a fixed eight participants, 1,024 predictions took **0.466 / 0.463 ms in Niral, 0.537 / 0.408 ms in C++, and 0.639 / 0.629 ms in Rust** (warm medians; first / reverse run). C++ and Niral traded places. Do not infer general language rankings: the kernels, scratch allocation, scheduling, host/input handling and generated binaries differ. All three produced exactly the expected 8,192 scores.

In these separately interleaved runs, adaptive Niral took **0.546 / 0.697 ms** vs its original **1.931 / 1.861 ms** at 1,024. Alongside the scaling sweeps above, the observed warmed adaptive range was **0.491–0.697 ms**, with paired median gains **2.88×–3.93×**. The difference between two eight-participant builds on the same VM is a reason not to quote one throughput number as a guarantee.

## Independent cross-checks

The same ordinary affine-loop mechanism recognizes the rectangular 97-input, 77-output matrix fixture. At 1,024 input rows, [matrix measurements](../benchmarks/parallel-inference/matrix.json) show **1.588 ms** original vs **0.614 ms** adaptive (2.65× paired; **0.500 ms** forced eight), with all **78,848** results exact. At 83 rows the automatic threshold kept it serial: **0.120 / 0.123 ms** original/adaptive. This is an isolated rectangular matrix microbenchmark, not a BLAS comparison.

The [whole-image verification](../benchmarks/parallel-inference/verification.json) checks 44 default CPU executables byte-for-byte, including the old and new neural layout. Sixteen normal -O3 controls were also built with eight workers enabled; only the new neural fixture and the independent matrix changed. Both integer and binary64 GPU shader controls were byte-identical and independently revalidated, and the shipped 79,227-byte native bootstrap reproduced. These are controls against regression, **not a neural GPU benchmark**.

The full suite ran **322/322 with no skips** with the Khronos Vulkan validation layer enabled. The new tests deliberately exercise all four rounding modes, DAZ/FTZ, sticky incoming and worker-only flags, unmasked first-fault ordering after team reuse, live caller vector registers, source vs packed AST, short/freed/aliased buffers, per-record slab boundaries, empty/odd/overlarge counts, dynamic tile coverage, explicit admission rejection, failed thread creation and actual worker counts/joins. No speed or quality claim for training, autodiff, sparse networks, chess engines, GPUs or LLMs follows from this measurement.

## Reproduce

Use the exact parent checkout for the old serial compiler, Linux x86-64, Python 3, a C compiler for timestamp instrumentation, eight guest-visible physical-core identities, and for language controls C++17 and Rust with `slice::as_chunks`. The correctness suite and bootstrap are separate from timing.

```sh
python3 benchmarks/parallel-inference/bench.py --baseline ../niral-dc60abb8 --rounds 18 --output primary.json
python3 benchmarks/parallel-inference/bench.py --baseline ../niral-dc60abb8 --rounds 18 --reverse --output repeat.json
python3 benchmarks/parallel-inference/bench.py --baseline ../niral-dc60abb8 --references --rounds 16 --output languages.json
python3 benchmarks/parallel-inference/bench.py --baseline ../niral-dc60abb8 --references --rounds 12 --reverse --output languages-repeat.json
python3 benchmarks/parallel-inference/bench.py --baseline ../niral-dc60abb8 --references --matrix --rounds 12 --output matrix.json
python3 benchmarks/parallel-inference/verify.py --baseline ../niral-dc60abb8 --output verification.json
NIRAL_TEST_VULKAN_VALIDATION=1 python3 -m unittest discover -s tests
```
