# Exact binary64 scaling instead of division

Native `-O3` can now emit **multiply by 0.0625** for an ordinary scalar expression such as `distance/16.0`. This does not require a new operation, source edits, GPU support or relaxed arithmetic. The same rule applies to the volume renderer, image exposure, or any other Niral program.

## The safety boundary

For a *literal* divisor `c = ±2^k`, both the divisor and its reciprocal must be **normal, exactly representable binary64 values**. This admits `k = -1022 … +1022`. For finite numerators the mathematical results of `x / c` and `x * (1 / c)` are identical *before rounding*, so both operations perform just one rounding to the destination type. Overflow, subnormal results and signed zero remain possible and are not assumed away. The scalar instruction still executes even for `c=±1`; a signalling NaN is not treated as a no-op.

The emitter checks the literal bits: zero fraction, biased exponent 1 through 2045. It copies the sign bit and constructs the inverse's biased exponent as `2046 - exponent`. There is no approximate reciprocal instruction, host division, reassociation, or fused multiply-add. The numerator is evaluated once, at its original point. Both constants are normal so the change does not depend on subnormal *operands* being accepted by hardware.

**Other divisors keep division.** Examples include both zero signs, 3, 10, 0.1, subnormal divisors, 2^1023 (its inverse would be subnormal), and a divisor loaded from input. For example, `5.0/3.0` and `5.0*(1.0/3.0)` round to different binary64 values. A compile-time propagation that already proves a literal may expose a valid case, but the emitter does not speculate about the value of a variable.

[LLVM's constant-division transform](https://llvm.org/doxygen/InstCombineMulDivRem_8cpp_source.html) makes a similar distinction between exact inverses and general reciprocals allowed only with relaxed math flags. In compiled GCC C++ and Rust/LLVM code for this volume workload we observed multiply-based coordinate scaling. Niral still emits its own x86-64 code; the [new rule](../typed_x64.py) applies to the scalar FP emitter, not to the separate packed recurrence, C, Vulkan or self-hosted stage1 paths. Disable with `--no-exact-fp-scales` to recover previous native binaries.

## Results: two existing programs benefit

Two warmup rounds then 36 balanced, interleaved pairs on each of two pinned logical CPUs on the same Linux x86-64 host. One participant in each volume process, six deterministic poses; post-first measurement averages the five resident frames after warmup inside that process. Other workloads measure the whole process. Existing Niral sources and reference inputs are unchanged. Each disabled executable matched the previous compiler bit-for-bit.

| Median time | CPU 8: previous → new | CPU 5: previous → new | Paired difference |
|---|---:|---:|---|
| 256×144 emitting-volume renderer, ms/offscreen frame | 12.48 → 10.86 | 11.90 → 10.18 | **13% / 16% less** |
| NASA per-row exposure on 587,776 grayscale pixels, ms/process | 3.54 → 3.02 | 3.39 → 2.97 | **12% / 13% less** |
| Sphere/floor ray tracer, 640×360, ms/process | 87.62 → 84.84 | 83.39 → 83.44 | Near-flat repeat; **no reliable speed claim** |

Percentages are medians of within-round ratios, not ratios of displayed medians. Volume improved in 65/72 pairs and row exposure in 55/72. Niral reached **92–98 equivalent offscreen CPU frames/s** on the small volume scene. In the same trials, **C++ took 7.79 / 7.44 ms; Rust took 8.68 / 8.45 ms** and both remained faster than Niral. No physical GPU benchmark and no display frame rate are implied.

The volume pixel kernel had four eligible static division sites: two coordinate scales (`/64.0`), one displacement scale (`/32.0`), and the inner sample scale (`/16.0`). It still traces 1,769,472 samples per frame. The row-exposure program had one site executed once per pixel. The regular ray tracer generated 22 eligible static sites after inlining, but static count did not predict a consistent wall-clock win. The central-difference gradient, integer grayscale and Flight Helmet rasterizer executables were byte-identical; timing differences there are noise.

[Primary raw data](../benchmarks/exact-fp-scale/primary.json) · [repeat](../benchmarks/exact-fp-scale/repeat.json) · [verification and discarded alternatives](../benchmarks/exact-fp-scale/verification.json).

## Correctness and reproduction

* Full 221,184 volume pixels per implementation match independent integer geometry for all six poses. The photo output matches all independently computed RMS-adjusted bytes. Ordinary ray RGB and mesh color/depth controls also match.
* [Focused tests](../tests/test_exact_fp_scales.py) check every eligible **signed** divisor exponent, reject its neighbors and special values, and compare 24,984 native results with an integer-only bit-level rounding oracle. Inputs cover every numerator exponent, both signs of zero, subnormal ties, overflow, infinities and quiet/signalling NaNs.
* Separate native executions compare old and new result bits under all four x86 rounding modes, once with gradual underflow and once with hardware-supported flush controls. This is a Linux x86-64 execution check. Scalar Windows PE was generated, not executed. No change to source/packed formats or failure order.
* An alternative that rematerialized operands around inlined expressions removed eight stack references in the volume loop but had smaller, variable timing effects. Another zero-cleared conversion destinations; it did not improve repeatably on its own or combined with exact scales. Neither experimental change was kept.

Use the [existing six-program harness](../benchmarks/bound-inlining/bench_bindings.py) with pinned NASA and Flight Helmet fixtures, C++, Rust, Python and Pillow. The baseline checkout for this study is `8b81181989fec68d389c298b35738340976cd626`. Select two CPU IDs permitted by the machine:

```sh
python3 benchmarks/bound-inlining/bench_bindings.py fixtures --study exact-fp-scale --baseline ../niral-previous --cpu 8 --rounds 36 --output primary.json
python3 benchmarks/bound-inlining/bench_bindings.py fixtures --study exact-fp-scale --baseline ../niral-previous --cpu 5 --rounds 36 --reverse-order --output repeat.json
python3 niral.py opt-report benchmarks/volume-rays/volume.nr -O 3
python3 -m unittest discover -s tests -p test_exact_fp_scales.py -v
```
