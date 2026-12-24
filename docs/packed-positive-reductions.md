# Packed conditional sums in native -O3

Two independent sums often have the same structure: take the positive part of a varying value, multiply it by a scale, truncate it to an integer, and add it to a total. Niral now packs two such streams into baseline SSE2, keeping their values, steps and 64-bit totals in registers across iterations. This is a typed compiler rule, not a rendering or photo-processing instruction. It works on first-order updates written directly by the programmer as well as on second-order updates introduced by [exact polynomial recurrence lowering](exact-polynomial-loops.md).

## Why this change

Disassembly of the preceding volume binary showed a 204-byte inner body. It separately tested each density, scaled a positive result, and used a checked 64-bit scalar conversion, including a cold out-of-range branch, twice per sample. GCC compiling a hand-written scalar recurrence instead used two short conditional 32-bit conversions. Local experiments showed that changing the conditional branches to scalar clamps alone was not enough. Proven-safe narrower conversion and keeping both streams packed across all 48 steps were worthwhile together. Two-way unrolling and narrower totals were not needed and are not in the rule.

The new equivalent volume body is 37 bytes: copy the pair, `MAXPD` with +0, `MULPD`, `CVTTPD2DQ`, `PUNPCKLDQ` (widen to two nonnegative 64-bit values), `PADDQ`, two `ADDPD` updates, then decrement and branch. No array loads, live-value spills, per-lane branches or conversion slow-path checks are inside this vector loop. GCC compiling the hand-written SIMD control also emits one packed conversion per pair and schedules the state updates earlier; rustc/LLVM unrolls the packed conversion in the hot loop. Instruction sequence alone is not a performance measurement.

## Which loops qualify

- Linux x86-64 hosted native `-O3` only. No source, syntax, wire-format, C-backend, freestanding, Windows or shader change. Use `--no-packed-reductions` to disable this rule independently.
- The index must start at exactly zero, finish at a literal bound of 8–64, and advance by exactly one at the end. Both independent sums must be guarded by a strict positive test, and each state must advance by a stable step or by a step that itself changes by a stable second difference. The scale must be finite and positive. Neither record layouts nor function or slot IDs are special.
- The compiler abstractly runs a bounded dyadic interval proof for every iteration. It proves that all recurrence updates and active scales are exact finite binary64 (normal or zero) for all allowed inputs and that the positive scaled result is below 2³¹. The explicit i32 conversion truncates as before; accumulating in 64-bit lanes retains the original i64 wrapping behavior, even for nonzero extreme initial sums. Unknown ranges, oversized casts, NaN, subnormal-dependent arithmetic, inexact scales, effects in the loop, mixed dependencies, or exhausted proof fuel keep the original code.
- Masking negative lanes to zero **before** multiplying and converting avoids spurious precision flags from skipped negative fractions. The vector path never changes FP control state; if *any* MXCSR exception is unmasked, it runs the original scalar loop to preserve trap order. The final source-visible values, increments, counter and zero signs are restored. No FP reassociation or fast-math contract is needed. A late alias check revalidates the pattern after slot coloring.

## Results

Each four-way comparison used two warmups and 48 position/direction-balanced rounds on one pinned logical CPU, with opposite group orders on the second CPU. The preceding checkout was `3225d1df8a26aecd09590b03e28b3bf2cae15ced`; the ablated build reproduced its executable byte-for-byte. GCC 14.2 and rustc 1.100.1 used baseline x86-64 at optimization level 3. Medians below are **CPU compute milliseconds**, not displayed FPS or physical GPU measurements.

| Workload | Previous Niral | New Niral | Ordinary C++ | Ordinary Rust | Paired Niral time reduction |
|---|---:|---:|---:|---:|---:|
| Volume, CPU 8 | 3.256 | 2.683 | 6.852 | 7.898 | 17.6%, 45/48 faster |
| Volume, CPU 5 | 3.359 | 2.705 | 6.813 | 7.828 | 20.1%, 46/48 faster |
| Photo exposure, CPU 8 | 4.115 | 3.555 | 2.963 | 6.241 | 13.5%, 47/48 faster |
| Photo exposure, CPU 5 | 4.210 | 3.691 | 3.059 | 6.433 | 11.8%, 41/48 faster |

The volume renders six 256×144 frames at different runtime seeds, 48 samples per ray. All 221,184 pixels per engine match the independent integer oracle. Each process times the last five resident frames. The NASA Blue Marble photo integrates red highlight excess and blue shadow deficit between adjacent pixels at 32 left-aligned subpixel positions; its source uses explicit *first-order* streams and does not rely on polynomial-loop optimization. All 164,690 i64 integrals (1,317,520 bytes) match direct integer interpolation, not another recurrence. Including startup and file I/O, the paired improvement was 16–17% for the six-frame program and 9–10% for the photo. C++ still leads photo compute time.

**What about a tuned renderer?** Thirty separately balanced rounds per CPU, same six oracle frames, one worker:

| CPU | Automatic Niral | Hand-written scalar recurrence C++ / Rust¹ | Automatic Niral² | Hand-written SSE2 C++ / Rust² |
|---|---:|---:|---:|---:|
| 8 | 2.669 | 2.613 / 4.370 | 2.653 | **2.188 / 2.307** |
| 5 | 2.621 | 2.602 / 4.322 | 2.679 | **2.146 / 2.307** |

¹ Five-way run also includes the previous hand-tabled controls. ² Separate three-way run includes the exact same packed reduction algorithm hand-written in both reference languages. Manual SIMD assumes masked exceptions; Niral preserves an original scalar fallback. Niral is now close to the scalar-tuned C++ result on this scene, **not faster than the explicitly SIMD-tuned implementations**. This does not rank whole languages.

## Costs and checks

The extra guarded path can grow code: the volume ELF grew 14,128 → 18,224 bytes and the photo ELF grew 9,384 → 13,480 (both crossed one file-alignment page). Twenty paired fresh compiler CLI builds measured median enabled-minus-disabled costs of −2.44 ms for volume, +3.33 ms for exposure and +0.64 ms for unaffected grayscale; small numbers here are noisy, not a compilation speed claim.

With the rule off, all **41** executable comparisons reproduce the preceding checkout. With it on, the volume and exposure executables change; all **39** other controls stay byte-identical, including the prior Bézier resampler, terrain, helmet and ordinary sphere/floor rays. Integer and float Vulkan shaders are byte-identical and pass SPIRV-Tools validation. Source→native twice and packed→native give the shipped 79,227-byte stage1 executable, SHA-256 `512879b68a05442a8206236431bf10b39344caa7ce2c7e6c1a6eb6744dd5f379`. Native stage1 is unchanged; it did not gain this Python-hosted backend rule. Physical GPU and Windows runtime performance are untested.

The complete suite passed **297/297** with the Khronos validation layer enabled and no skips. The 12 added tests exercise both recurrence orders, random exact rational reference results, frame spills, post-loop observable state, signed zero, i64 wrap, i32 conversion cutoffs, unknown/unsafe inputs, bypass controls, two read-only shared lane inputs, four rounding modes, FTZ/DAZ, masked sticky flags, and unmasked scalar precision traps.

## Reproduce

Use an adjacent baseline checkout at the revision above, the SHA-256-pinned [photo fixture](../benchmarks/real-world/README.md), and logical CPU IDs available on the host.

```sh
python3 niral.py opt-report benchmarks/volume-rays/volume.nr -O3
python3 niral.py opt-report benchmarks/packed-reductions/exposure.nr -O3
python3 niral.py build benchmarks/volume-rays/volume.nr -O3 --no-packed-reductions -o /tmp/volume-old
python3 -m unittest discover -s tests -p 'test_packed_reductions.py' -v
NIRAL_TEST_VULKAN_VALIDATION=1 python3 -m unittest discover -s tests -v
python3 benchmarks/packed-reductions/bench.py --cpu 8 --rounds 48 --baseline ../previous --fixture /path/to/blue-marble.jpg --output cpu8.json
python3 benchmarks/packed-reductions/bench.py --cpu 5 --rounds 48 --reverse-order --baseline ../previous --fixture /path/to/blue-marble.jpg --output cpu5.json
python3 benchmarks/polynomial-loops/tuned_controls.py --cpus 8 5 --rounds 30 --output tuned-controls.json
python3 benchmarks/packed-reductions/tuned_simd.py --cpus 8 5 --rounds 30 --output manual-simd.json
python3 benchmarks/packed-reductions/verify.py --baseline ../previous --output verification.json
python3 benchmarks/packed-reductions/compile_cost.py --cpu 6 --output compile-cost.json
```

Raw receipts: [CPU 8](../benchmarks/packed-reductions/cpu8.json), [CPU 5](../benchmarks/packed-reductions/cpu5.json), [manual scalar and table controls](../benchmarks/packed-reductions/tuned-controls.json), [manual SIMD controls](../benchmarks/packed-reductions/manual-simd.json), [compile cost](../benchmarks/packed-reductions/compile-cost.json), [binary and shader compatibility](../benchmarks/packed-reductions/verification.json).
