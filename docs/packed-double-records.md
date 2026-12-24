# Vectorizing checked binary64 records without changing their arithmetic

On Linux x86-64, the optimizing compiler can turn two iterations of an ordinary float-buffer loop into one pair of SSE2 operations. It handles a flat array of doubles as well as interleaved two-double records. There are no new intrinsics, source annotations, packed-AST opcodes or CPU requirements.

## What the compiler proves

1. The existing range proof supplies one live buffer and a nonwrapping sequence of whole 8- or 16-byte records. Only checked double loads/stores (`x16`, `x17`) at disjoint member offsets 0 and 8 qualify. Start addresses may be unaligned. No mask permits reading a nonexistent lane.
2. A small per-record value graph follows local arithmetic, repeated values, both source fields, and reads of a field written earlier in that record. Invariant scalar arguments are broadcast once. Each binary64 addition, subtraction, multiplication, division or square root rounds separately, in the scalar operand order; negation flips the sign bit. The existing, separately disableable exact power-of-two scaling rule is also respected. No fast-math mode, reassociation or fused multiply-add is used.
3. A map can also update **one** scalar sum or difference. Only the independent term is computed in parallel: the previous value, low lane and high lane are accumulated in source order. For example, `1e16, 1, -1e16, 1` starting at zero must give **1**, not a result from a different grouping. This limits reduction throughput by design.
4. Scalar tails use the original body. Unproved spans fall back to the ordinary checked loop, preserving invalid-buffer/access traps, zero-trip behavior and partial-record cases. If the host unmasks a floating-point exception, the whole numeric loop stays scalar so a fault in a later lane cannot preempt an earlier record's exception. The rounding and denormal modes of the current thread are never changed.
5. A bounded register-allocation dry run rejects excess temporary or capture pressure rather than spilling blindly. Branches, observable calls, cross-record reads, ambiguous writes, integer/float conversions and other unsupported expressions stay scalar. Programs using the parallel-map runtime, Windows and freestanding code paths are unchanged. Ordinary serial native `-O3` is the only affected configuration. This does not replace a full dependence or alias analysis.

For a flat array, each 16-byte load or store handles two consecutive values. For interleaved records, the two low/high loads are eight bytes each so the compiler need not read or overwrite an unrelated field. An early trial using a low-half-preserving load slowed the UV case; the accepted load uses `movsd` from memory, which clears the unused high half before inserting the second lane with `movhpd`.

### Why this approach

The [LLVM vectorizers](https://llvm.org/docs/Vectorizers.html) and [GCC vectorizer](https://gcc.gnu.org/onlinedocs/gccint/Vectorization.html) are useful references for reasoning about independent iterations, reductions and fallback paths. Niral uses its own direct machine-code emitter; it does not invoke either compiler to generate its native programs. As a control, ordinary scalar C++ and safe-slice Rust source were compiled without intrinsics or host-specific ISA flags: both emitted packed additions and multiplications for the UV transform. This comparison does not imply comparable coverage to those optimizers.

## What changed on real inputs

Two **new workloads** deliberately exercise a general feature, not the existing ray/mesh rasterizers. The old compiler, new compiler, C++ and Rust each run the same operation and write the complete result. Each measurement verifies the resulting bytes against an independent oracle:

- **Flight Helmet atlas coordinates:** read all 55,392 actual `TEXCOORD_0` pairs, expand glTF binary32 to binary64 exactly, then apply one affine rotation/scale/translation. The two fields of every record are overwritten in place. This is mesh preparation, **not rendering**.
- **NASA Blue Marble tone curve:** decode the source JPEG into 587,776 luminance samples and convert them to linear-light binary64, then apply a global tone curve with a runtime knee. This is a separate numeric workload, not the previous byte-grayscale benchmark. JPEG decode and buffer preparation are outside the measurements.

**Kernel-only median milliseconds:** AMD EPYC 9V74, 48 interleaved rounds per CPU following two warmup rounds; the second run reverses contender order. Compiler versions were GCC 14.2 and rustc 1.100.1. Paired percentages use the median ratio within a round rather than the ratio of reported medians.

| Kernel | Logical CPU | Previous Niral | New Niral | C++ | Rust | Paired Niral time reduction |
|---|---:|---:|---:|---:|---:|---:|
| Atlas transform | 8 | 0.0756 | 0.0384 | 0.0381 | 0.0310 | 49.3% |
| Atlas transform | 5 | 0.1137 | 0.0466 | 0.0462 | 0.0356 | 53.9% |
| Tone curve | 8 | 0.8023 | 0.3996 | 0.3797 | 0.3915 | 49.7% |
| Tone curve | 5 | 0.8102 | 0.4035 | 0.3948 | 0.3999 | 50.6% |

The new Niral atlas loop was close to C++, but Rust had the shortest median both times. The tone curve approached, but did not beat, the C++ or Rust kernel medians. These are small kernels; whole-program gains are smaller: **3.1% / 6.4%** paired for atlas and **6.4% / 5.3%** for tone. Whole-process times include startup, reading, allocating and writing the entire result, and are noisy. These measurements establish neither a renderer FPS increase nor a language-wide performance ranking.

[First run](../benchmarks/packed-doubles/primary.json) · [Independent pin/reversed order](../benchmarks/packed-doubles/repeat.json) · [CPU/shader verification](../benchmarks/packed-doubles/verification.json). The records include every individual measurement, fixture and output digests, versions and flags. The old Niral binaries were built using the actual parent; in every case the new compiler with `--no-packed-doubles` reproduced the parent byte for byte.

## Reproduce and inspect

Use Linux x86-64, Python 3 + Pillow, C/C++ and Rust toolchains, and the [original asset-download instructions](../benchmarks/real-world/README.md#reproduce). Place the source JPEG, glTF and binary buffer together in `$fixtures`. The harness checks their exact digests; nothing is downloaded by the benchmark.

```sh
python3 niral.py opt-report benchmarks/packed-doubles/uv.nr
python3 niral.py build benchmarks/packed-doubles/uv.nr --no-packed-doubles -o scalar
python3 benchmarks/packed-doubles/bench_numeric.py "$fixtures" --baseline "$parent" --cpu 8 --rounds 48 --output primary.json
python3 benchmarks/packed-doubles/bench_numeric.py "$fixtures" --baseline "$parent" --cpu 5 --rounds 48 --reverse-order --output repeat.json
python3 benchmarks/packed-bytes/verify_records.py --study doubles --baseline "$parent" --output verification.json
python3 -m unittest discover -s tests -p test_packed_doubles.py -v
```

Use available CPU IDs on your machine. The historical parent is `7b657549f767c6729c1ed146962c498114581ea0`. For shader verification install the same SPIR-V toolchain and validator as the GPU receipt. The counters are `packed_f64_record_loops` and `packed_f64_ordered_folds`. All 35 historical CPU program/option combinations kept identical binaries with default options; only the two new workloads changed as expected. The two original Vulkan shaders were identical and passed Vulkan 1.1 validation. No physical GPU or Windows performance was measured.

On this checkout **258 tests** passed, including 11 new differential tests covering unaligned/odd tails, runtime coefficients, field forwarding, raw IEEE-754 values and NaN payloads, cancellation, rounding modes, denormals, unmasked exception order, zero-trip errors, and conservative fallback. Stage1 rebuilt to the identical 79,227-byte shipped executable (`512879b68a05442a8206236431bf10b39344caa7ce2c7e6c1a6eb6744dd5f379`) twice from source and once from packed AST with an empty PATH.
