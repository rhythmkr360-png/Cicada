# Vectorizing checked byte records on one CPU

The Linux x86-64 optimizing backend can process independent records in a byte buffer using baseline SSE2 at `-O3`. Existing Niral code and its packed encoding do not change. This is **loop vectorization** (different iterations become different lanes), not an intrinsic, a new language feature, multithreading or a GPU dispatch.

## What qualifies

An existing guarded buffer loop must prove that every byte of every record lies inside one live buffer. Each iteration advances by 1, 2 or 4 bytes and uses only constant member offsets in that record. A separate element-count induction is also permitted when its value need not enter the calculation. The compiler builds a small value graph of the record: bounded integer arithmetic, comparisons with results 0/1, division or remainder by a positive power of two, validated byte writes, and optionally one wrapping integer sum or difference of a byte-valued term. It can forward a store to a subsequent read of that member, and preserves every byte the source did not write.

The planner chooses the narrowest legal lane for the *entire calculation*, not only the output byte. It checks intermediate bounds, instruction availability and signed-compare limits. Narrow lanes give 16 byte or 8 word records; wider intermediates give 4 dword records. For example, the grayscale loop reads four RGBA records together, multiplies three color channels, computes the luma and sums it, writes three equal bytes per pixel and retains the original alpha. A NUL-byte count on a mesh buffer instead uses 16 simultaneous comparisons and a horizontal byte sum. Neither program or formula is recognized by name.

A dry run rejects excessive temporary-register pressure. Nonlocal reads, unknown writes, possible integer or byte-store traps, unsupported arithmetic, floating point, calls, observable intermediate output, and cross-record dependencies do not qualify. A failed runtime probe takes the previous checked loop in source order: it does not introduce an earlier error or read a skipped iteration. Unaligned starts are legal. Packed loads cover **only whole groups**; the scalar tail handles the remaining records. Reductions commit their wrapped result before the tail. No buffer check, handle ABI or external declaration changes.

Only the normal serial Linux x86-64 backend uses this pass. Programs using `x21`, `x22` or `x23`, the native stage1 compiler, other optimization levels and shader generation are unaffected. There are no AVX instructions or blanket vectorization of arbitrary array loops.

## Measured results

Each experiment ran 48 paired rounds on **one logical CPU** of the same AMD EPYC host. The second run used another logical CPU and reversed the contender order. Timings are whole-program milliseconds: process startup, file input, processing and checksum printing. They exclude compilation, JPEG decode and output file writing. Old Niral executables were compared byte-for-byte against `--no-packed-bytes` before timing. All four implementations were checked against an independent oracle before timing; each timed result was checked too.

| Workload and pinned CPU | Old Niral median | New Niral median | C++ median | Rust median | Paired time reduction vs old |
|---|---:|---:|---:|---:|---:|
| NASA grayscale, CPU 8 | 4.82 | 3.34 | 5.84 | 4.55 | 33.4% |
| NASA grayscale, CPU 5 | 4.50 | 3.30 | 5.48 | 4.39 | 29.0% |
| Count NUL bytes in Khronos Flight Helmet binary, CPU 8 | 7.26 | 5.14 | 8.19 | 7.12 | 31.6% |
| Same count, CPU 5 | 6.47 | 4.23 | 7.43 | 6.75 | 35.0% |

Paired reductions are the median of matched new/old time ratios, not a ratio of the separate median columns. The NASA source itself is unchanged; every one of the **2,065,920 RGBA bytes** (960 × 538 pixels), including alpha, matched independently, with luma sum 15,995,620. All implementations counted **130,637 NUL bytes in the 3,227,148-byte asset**. This is inspection of the binary data, not mesh rendering. These are two short end-to-end results on one machine, including different standard-library startup and I/O costs. They are not measures of relative GPU performance, isolated instruction throughput, FPS or overall language speed.

The approach follows the dependence/legality, lowering and scalar-remainder separation familiar from [LLVM's loop vectorizer](https://llvm.org/docs/Vectorizers.html) and the target-specific operation requirements in [GCC's vectorization documentation](https://gcc.gnu.org/onlinedocs/gccint/Vectorization.html). LLVM and GCC are **not** dependencies of the Niral implementation. The independent reference programs use plain C++ and Rust with target-baseline `-O3`/opt-level 3, no forced intrinsics. Inspecting the emitted Niral machine code shows `movdqu`, `pmullw`, `paddd` and `psadbw` in the photo loop, and `pcmpeqb` + `psadbw` in the byte count.

## Reproduce

See the [primary](../benchmarks/packed-bytes/primary.json) and [repeat](../benchmarks/packed-bytes/repeat.json) receipts for raw per-round timings, tool versions, fixture digests, program hashes and independent expected output. Get the original NASA JPEG and Khronos binary as described in [real-world fixtures](../benchmarks/real-world/README.md); install Pillow and use rustc and a C++17 compiler. Use two logical CPUs available on your machine. `PREVIOUS` is an actual checkout at `4a928846f156338dcf3fe2df3af2cc1dc5a63c63`.

```sh
python3 niral.py opt-report benchmarks/real-world/grayscale.nr
python3 niral.py opt-report benchmarks/real-world/grayscale.nr --no-packed-bytes
python3 benchmarks/packed-bytes/bench_records.py FIXTURES --baseline PREVIOUS --cpu 8 --rounds 48 --output primary.json
python3 benchmarks/packed-bytes/bench_records.py FIXTURES --baseline PREVIOUS --cpu 5 --rounds 48 --reverse-order --output repeat.json
python3 benchmarks/packed-bytes/verify_records.py --baseline PREVIOUS --output verification.json
python3 -m unittest discover -s tests -p test_packed_bytes.py -v
python3 -m unittest discover -s tests -q
python3 bootstrap/verify_stage1.py
```

The [compatibility receipt](../benchmarks/packed-bytes/verification.json) covers 34 native executables against the prior compiler: all 34 ablations matched exactly, and 33 default builds matched (the sole intended change was the grayscale program). Ray tracing, terrain/helmet rendering, gradient, row exposure, pattern search and volume rendering were unchanged. Both previous image and volume SPIR-V programs remained byte-identical and passed Vulkan 1.1 validation using the same shader toolchain. No GPU throughput was measured.

On the recorded compiler checkout all **247 tests** passed, including 12 new differential tests. Native stage1 rebuilt to the identical 79,227-byte shipped executable twice from source and once from the packed AST with an empty PATH. The optimization itself remains in the optimizing compiler, not stage1.
