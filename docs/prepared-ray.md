# Reflective-room lighting mathematics: Cicada and C

This is a **renderer algorithm comparison**, not a new compiler optimization. All Cicada variants compile with the same Star Thought compiler; the standard language/compiler does not automatically rewrite a user's floating-point equations.

The scene stays fixed: 320×200 RGB pixels, the same two glossy spheres, six reflective room planes, four lights, the same color/material settings, and up to four ray bounces. The original optimized C++ renderer in the repository supplies the frozen pixel oracle. A standalone C17 implementation provides a closer algorithm-matched C baseline (the C scene table is `const`; the older C++ table is mutable).

## Research context

The [OpenAI mathematics research catalogue](https://github.com/openai/math/blob/main/overview.tex) was reviewed for applicable computation-saving methods. It includes theoretical results on large matrix multiplication and arithmetic complexity; no directly applicable small-vector ray-sphere rendering algorithm was identified in the catalogue. The techniques tested below are elementary geometric and algebraic simplifications of our existing renderer, not implementations of those research manuscripts.

## Three mathematical variants

1. **Prepared sphere intersections.** Each reflection prepares `a=start-center` and `c=dot(a,a)-radius*radius` once before testing its four lights. Each shadow intersection uses `b=dot(a,dir)`, `h=b*b-c`; the root calculations and ordered threshold tests remain as before. Preparing values avoids recomputing them for each light.
2. **Prepared + squared distance.** Reuse the length calculation's `ll2=dot(q,q)` directly in the attenuation `5.2/(ll2+1)`, rather than square the rounded `sqrt(ll2)` again. Mathematically those distances are identical, but the two binary64 expressions can round differently.
3. **Direct shadows + axis reflections.** Also use a boolean shadow function that checks the same two roots against the near threshold and light distance instead of returning the distance or a FAR sentinel. For an axis-aligned room plane, reflection is simply the sign reversal of the corresponding direction component; sphere reflections retain the full vector formula. All variants keep the original direction normalization.

These are source-level choices for the finite reference scene. The direct-shadow predicate assumes light distances below the original FAR sentinel; the axis reflection identity assumes exactly unit basis normals. Do not treat these as universal bitwise-equivalent substitutions for nonfinite values, different rounding environments, or arbitrary geometry. The rendered RGB channels, not every intermediate FP bit or exception flag, are the exact comparison below.

## Reproducible results

Whole-process median milliseconds (lower is better), 40 paired randomized rounds on each of two pinned CPUs. Intel Xeon Platinum 8573C, GCC/G++ 14.2; `-O3 -march=x86-64 -fno-fast-math -ffp-contract=off`, C17 or C++17 respectively. Cicada native `-O3 --ownership checked`. No timed pixel-output writes.

| Algorithm | Cicada CPU 5 | C CPU 5 | Cicada CPU 8 | C CPU 8 |
|---|---:|---:|---:|---:|
| Original | 24.483 | 21.683 | 24.699 | 22.116 |
| Prepared spheres | 24.117 | 21.324 | 24.389 | 21.826 |
| Prepared + squared distance | 24.366 | 21.249 | 24.807 | 21.800 |
| Direct shadows + axis reflections | **23.353** | **20.969** | **23.661** | **21.374** |

Original C++: 22.552 and 22.979 ms respectively. The combined renderer uses about **4–5% less elapsed time in Cicada**, and 3.3–3.4% less in C by medians. Cicada's combined variant wins 63 of 80 paired rounds against its own original and has median paired throughput **1.044–1.055×**. Matched optimized C still uses less time; this is not a claim of twice C's speed. Prepared terms and squared distance on their own do not yield a strong Cicada speedup.

All **192,000 RGB components of the 64,000 pixels** matched the original C++ oracle in every version: source native O3, packed source identical native output, native O0 pixel output, C backend pixel output, and standalone optimized C pixel output. Complete pixel checksum is 814910394356. Each timed process verifies that checksum.

Other explored ideas were not adopted as optimizations: omitting all reflected-vector normalization changes the reference pixels; caching neighboring raw loads, dense integral dispatch and grouped SSE2 divisions did not justify general compiler changes on the current room benchmark; light-facing early-culls and per-axis shadow bounds had inconsistent or slower timings. The renderer comparison above retains the original compiler and legacy original scene.

Run without timing, or add valid local CPU IDs:

```sh
python3 benchmarks/prepared-ray/verify.py --output /tmp/prepared-ray.json
python3 benchmarks/prepared-ray/verify.py --output /tmp/prepared-ray.json \
  --cpu 5 --cpu 8 --rounds 40
```

[Source programs and standalone C](../benchmarks/prepared-ray/) · [complete timing, source and output hash receipt](../benchmarks/prepared-ray/verification.json).
