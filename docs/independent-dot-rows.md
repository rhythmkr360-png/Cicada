# Automatic row tiling for ordered matrix reductions

A single strict sum has a dependency chain: each addition needs the preceding
one to finish. A bank of separate dot products has many such chains. On Linux
x86-64 at `-O3`, Niral now recognizes eligible nested loops and computes eight
independent outputs together. Each SSE2 instruction handles two rows, not
two pieces of the same sum. No new source primitive, model layout, worker
thread, AVX/FMA requirement, blanket reassociation or fast-math option.

## What is accepted

* The output loop advances one row at a time. Its inner loop starts at zero
  and consumes 4–4096 consecutive binary64 pairs (constant width), updating
  one sum using addition or subtraction. One input is shared across output
  rows, the other has a proved constant positive row stride. The product's
  left/right order is retained even if the shared input is on the right.
* A row starts from a floating literal or a checked, shared/per-row load. Its
  only store is one contiguous binary64 output. An optional strict scalar
  lower or upper clamp to a matching literal is supported.
* Before issuing arithmetic the compiler checks bounded counts, live handles,
  non-aliasing of the destination, the **complete** readable/writable byte
  spans, and ordinary masked floating-point exceptions. All address increments
  are proved with modular integer arithmetic. Even unaligned spans are valid.
  Read-only inputs may alias each other. If there is a possible read/write
  alias, short buffer, freed handle, unsupported address, or unmasked FP trap,
  the original ordered loop takes over; the guard does not itself trap.
* Within a tile, each lane executes the original separate rounded multiply
  and add/subtract in ascending index order. The clamp uses the original
  ordered comparison, not a NaN- or signed-zero-changing maximum. Live
  counters and the last accumulator are restored. Incomplete row tiles use
  the old scalar loop, including its source-order validation.
* This is **one CPU core**. The optimization is in the Python-hosted native
  compiler and does not alter the bootstrap compiler, source/packed format,
  memory ABI, Vulkan shaders or existing parallel-map runtime.
  `opt-report` counts `independent_dot_row_loops`; `--no-row-tiles` turns
  off just this pass. It is also off when ordered dot optimization or native
  buffer-range proofs are disabled.

## Measured workloads

1. The unchanged [dense network](../benchmarks/neural-inference/dense.nr):
   128 inputs, 64 ReLU units, 8 logits; one prediction or a batch of 64.
2. An unrelated rectangular product: 83 query rows × 97 features times the
   transpose of 77 feature rows. It computes all 6,391 matrix values with
   no bias or activation. The physically contiguous right-hand rows are
   supplied up front in **all** implementations; this is not a benchmark
   of packing, a BLAS library, or unconstrained matrix layouts.

Each column is a median in **microseconds** for one whole warmed invocation,
not an average across cores. Two affinity-pinned CPU runs were conducted
separately on an AMD EPYC 9V74. GCC 14.2 / Rust 1.100.1 use baseline x86-64,
optimization level 3, no FMA contraction, and no fast-math. Niral uses its
ordinary unchanged input programs at both commits. Plain C++ and Rust use
one row accumulator; their 4- and 8-row controls manually express equivalent
tiling in source and use the same flags. All eight versions are interleaved
within every round. Larger network/LLM inference, training, GPUs, mobile CPUs
and true multithreaded inference are not measured.

| Core | Workload | Old Niral | New Niral | Plain C++ | Plain Rust | C++ tile 4 | Rust tile 4 | C++ tile 8 | Rust tile 8 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 8 | One prediction | 5.61 | 1.76 | 5.00 | 5.08 | 1.99 | 2.07 | 1.50 | 1.73 |
| 5 | One prediction | 5.61 | 1.75 | 5.00 | 5.11 | 1.98 | 2.06 | 1.51 | 1.72 |
| 8 | Batch of 64 | 366.44 | 95.71 | 328.53 | 317.44 | 110.89 | 113.02 | 79.08 | 90.23 |
| 5 | Batch of 64 | 389.49 | 95.59 | 321.63 | 314.20 | 110.78 | 113.01 | 79.07 | 90.05 |
| 8 | Matrix | 382.33 | 117.54 | 310.31 | 365.30 | 137.70 | 129.46 | 130.06 | 113.93 |
| 5 | Matrix | 339.95 | 117.27 | 314.92 | 313.88 | 137.75 | 129.16 | 129.35 | 113.88 |

Across 32 paired rounds per core, the median old/new speedup was 3.18×/3.21×
for one prediction, 3.73×/4.00× for 64, and 2.92×/2.89× for the matrix. These
are medians of paired ratios, not divisions of medians. The new compiler won
every pair on both cores. The tuned 8-row C++ and Rust networks still beat
Niral; on the matrix, the 8-row Rust control was slightly faster and C++
slower. These measurements do not rank languages in general.

Three passes warm each process, then two monotonic markers enclose one
additional pass. Compilation, loading, allocation, output writing and process
startup are excluded. Every output is verified against an independent
integer oracle with signed dyadic inputs after **every** measurement.
Separate differential tests use nonexact arithmetic, NaNs, infinities, signed
zero, the four rounding modes, sticky flags, unmasked exception order, invalid
spans, aliases and unaligned offsets. The raw logs include compiler flags,
binary/fixture hashes, core, sample order and per-sample times.

## Reproduce

On Linux x86-64 with Python 3, C++, and Rust with slice `as_chunks` support,
choose CPU IDs available to the process:

```sh
git worktree add --detach ../niral-row-baseline fb6df9a7ab4341dc352185331c89694479c87eec
python3 benchmarks/row-tiles/bench.py --baseline ../niral-row-baseline --cpu 8 --rounds 32 --output /tmp/row-cpu8.json
python3 benchmarks/row-tiles/bench.py --baseline ../niral-row-baseline --cpu 5 --rounds 32 --reverse --output /tmp/row-cpu5.json
python3 -m unittest discover -s tests -p 'test_row_tiles.py' -v
python3 benchmarks/row-tiles/verify.py --baseline ../niral-row-baseline --output /tmp/row-verification.json
```

[Benchmark sources and raw samples](../benchmarks/row-tiles/) and
[whole-binary regression receipt](../benchmarks/row-tiles/verification.json).
The last command also needs the Vulkan shader validator and GLSL compiler.
