# Precompute exact numeric expressions that depend only on a loop counter

The volume renderer evaluates **1,769,472 depth samples** per frame (256×144 rays × 48 samples). The same 48 values for the depth coordinate and its derivatives used to be calculated again for every ray. Inspecting the ordinary C++ and Rust references showed two different choices: GCC 14 emitted a scalar integer-to-double conversion and scalar multiplications; rustc 1.100.1/LLVM grouped sample coordinates into SIMD lanes, converting and multiplying the packed values. Neither source explicitly precomputes these weights.

At native Linux x86-64 `-O3`, Niral now asks a different question: *do any of these expressions have exactly the same bits at iteration j every time the loop runs?* If so, a small read-only table can replace the repeated arithmetic. The unchanged volume renderer uses four 48-entry binary64 tables (1,536 data bytes total). These hold the two offsets in the image plane and the two squared depth terms. Per-ray coordinates, density comparisons, accumulations, conditional casts and output still execute at runtime. The compiler does not recognize a renderer by name.

## Two independent workloads

The second workload computes two measurements over each 32-pixel horizontal window of a NASA Blue Marble image: a weighted brightness and a weighted left/right slope. These need different even/odd functions of sample position. Ordinary Niral loops compile into two tables, taking 512 bytes. No input image data or function results are baked into the program.

| Workload / logical CPU | Previous Niral | Automatic tables | Ordinary C++ | Ordinary Rust | Paired Niral time saved |
|---|---:|---:|---:|---:|---:|
| Volume, CPU 8 | 8.417 ms | **5.925 ms** | 7.394 ms | 8.559 ms | 30.0% |
| Volume, CPU 5 | 8.322 ms | **5.605 ms** | 7.037 ms | 8.112 ms | 30.7% |
| Photo window, CPU 8 | 5.278 ms | **3.675 ms** | 3.994 ms | 4.256 ms | 28.9% |
| Photo window, CPU 5 | 4.691 ms | **3.211 ms** | 3.487 ms | 3.841 ms | 30.8% |

Each row is a median compute time. The percentage is computed from the per-round ratios. In 48 balanced, interleaved rounds per core, Niral was faster than its prior compiler in 95/96 volume pairs and 91/96 photo pairs. Including startup and file I/O, paired photo time fell by 15% and 23%. The volume result is about **169–178 offscreen CPU frames/s at this resolution**, not display FPS or a physical GPU measurement. No claim is made about other 3D workloads. All 221,184 pixels across six volume seeds matched the independent integer geometry reference; the 151,790 signed output moments matched an independent integer-weight calculation across every valid 32-pixel window of the 384×215 photo.

**Manually tuning C++ changes the ranking.** In a separate two-core comparison of 24 balanced rounds per core, the same four weights were explicitly placed in compile-time tables in the C++ and Rust sources. All six frames still matched. The unmodified Niral source ran at **5.57 / 5.80 ms**, manually tabled C++ at **4.92 / 4.79 ms**, manually tabled Rust at **7.84 / 7.60 ms**. Niral did better than the ordinary sources in these tests; it did not beat tuned C++, nor is precomputation exclusive to Niral.

## What makes a lookup legal?

* A fresh local starts at zero directly before a `counter < literal` loop and is updated only by one final `+1`. Count is 8–64; dynamic starts, mutation, alternative steps and nested induction in the candidate body stay on the scalar path. The same live counter is used for indexing. No user-provided buffer can choose a table index.
* Symbolic i64 addition, subtraction and multiplication use Niral wrapping semantics. For integer-to-float casts and binary64 arithmetic, every computed intermediate must be exactly representable and finite, and either normal or zero. Rational bounds, not host approximate rounding, decide. Inexact divisions, overflow, subnormal values and possible exceptions do **not** become tables.
* Exact cancellation can produce different signed zeros depending on the hardware rounding direction. Those bits cannot be baked in. The analysis tracks both possibilities; for example, squaring the same value again fixes its zero sign to positive. Dynamic branches invalidate changed local facts. Calls, bindings with effects, traps, and buffer access order are retained; only unused declarations of proved-total arithmetic are removable.
* The compiler admits 2–6 distinct derived tables per selected loop; each expression must represent at least three operations including its dependencies. It caps static proof work (262,144 scalar element evaluations) and added table data (32 KiB per generated module). Compile-time and executable-size cost are a tradeoff: the volume ELF grew from **14,128 to 18,224 bytes** including page alignment; the window ELF remained 13,424 bytes. See the [paired fresh-process compiler timings](../benchmarks/induction-tables/compile-cost.json).
* The compiler reuses the existing exact constant pool and emits indexed native memory operands. In a checked buffer fast path, any live buffer-base/cursor registers are preserved. No source syntax, packed opcode, ABI, ownership rule, GPU code or runtime library changed. `--no-induction-tables` isolates this native backend rule; `opt-report` reports selected loops, sites and table bytes.

In 20 alternating fresh-process builds on CPU 5, the median paired extra build time was **6.2 ms for the volume program**, **0.8 ms for the window filter** and **0.03 ms for unchanged grayscale**.

All **274 tests passed** with Khronos validation enabled and none skipped. This includes sixteen generated dyadic programs, mixed rounding/flush-to-zero modes, an unmasked inexact exception, early traps, branch-dependent values, a checked byte cursor, and two simultaneously live buffer bases with a spilled index. All 39 native ablations matched the prior compiler byte-for-byte; only the volume and new window cases changed on default settings (37 native controls unchanged). Both Vulkan 1.1 SPIR-V images were validated and unchanged. Rebuilding stage1 twice from source and once from packed AST reproduced the shipped 79,227-byte executable.

## Reproduce

Use a matching checkout of the preceding revision `9c6a675a5c7c7f8ff6c5cc78a3f4fad8b819a356`, an official pinned Blue Marble JPEG, Linux x86-64, Rust, C++, Pillow, and accessible logical CPU IDs. No hardware GPU is required for the CPU timings.

```sh
python3 benchmarks/induction-tables/bench.py --baseline ../niral-before --fixture /path/to/blue-marble.jpg --cpu 8 --rounds 48 --output /tmp/cpu8.json
python3 benchmarks/induction-tables/bench.py --baseline ../niral-before --fixture /path/to/blue-marble.jpg --cpu 5 --rounds 48 --reverse-order --output /tmp/cpu5.json
python3 benchmarks/induction-tables/compare_tables.py --cpus 8 5 --rounds 24 --output /tmp/hand-tabled.json
python3 benchmarks/induction-tables/compile_cost.py --cpu 5 --output /tmp/compile-cost.json
python3 benchmarks/induction-tables/verify.py --baseline ../niral-before --output /tmp/verification.json
NIRAL_TEST_VULKAN_VALIDATION=1 python3 -m unittest discover -s tests
python3 bootstrap/verify_stage1.py
```

[CPU 8 timing and exact-output receipt](../benchmarks/induction-tables/cpu8.json) · [CPU 5 reverse-order timing](../benchmarks/induction-tables/cpu5.json) · [explicit-table reference comparison](../benchmarks/induction-tables/manual-controls.json) · [whole native executable and shader comparisons](../benchmarks/induction-tables/verification.json).
