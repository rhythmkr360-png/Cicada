# Compute an argument once, even after a function is inlined

A fast call is still expensive when a five-operation helper is called 3.54 million times per frame. The fix is **not** a special instruction for distance, gradients or ray marching. Native Niral `-O3` can now bind a computed scalar argument once and reuse that value when it expands a small helper. Existing source and packed programs need no changes.

## What the machine code showed

The [volume renderer](../benchmarks/volume-rays/volume.nr) calls `@7(ddd)d=$0*$0+$1*$1+$2*$2` twice per sample. Each call receives computed coordinates; duplicating them merely because a coordinate is squared would be wrong for an effectful expression and potentially expensive even for a pure one. The previous expression inliner therefore left these calls in place.

In optimized x86-64 output from GCC 14.2 and Rust 1.100.1, the squared-distance arithmetic already appeared inline, without such a call. Rust also emitted packed-double multiplies. The old direct Niral binary had two call sites at file offsets `0x125f` and `0x12e5`. The target at `0x1022` saved three XMM registers to stack, copied the arguments, executed three multiplies and two adds, then restored the three registers. On the caller side, producing the arguments also involved temporary stack traffic. Every one of the 256×144 pixels executes 48 samples, hence 256×144×48×2 = **3,538,944 dynamic calls per frame**. The new pixel kernel has neither call; no new packed-multiply/vector pass was added.

## How the typed IR changes

For example, a call to `square(next())` used to be left alone when the body read its parameter twice. A naive expansion to `next()*next()` is incorrect. The new transformation is conceptually:

```
let fresh: type_of_argument = next()
return fresh * fresh
```

For multiple arguments the inliner binds them left-to-right, before computing the result. This includes unused arguments if evaluating them could fail or have effects; an enclosing short-circuit expression still decides whether the call happens. An ordinary unmodified scalar caller variable can be used directly because Niral has no mutable references to another frame's local slots. Other actuals get fresh typed slots. The original operation order, wrapping integer behavior, checked failures and binary64 arithmetic stay in place. Existing cleanup removes only provably unnecessary values; existing liveness and register allocation decide where retained values live.

This extends [the block inliner](../block_inline.py) rather than adding a new source/wire operation or building another optimizer for one example. Eligibility is independent of function names, IDs and workloads: known scalar expression nodes only; at most 14 original nodes and eight parameters; a formal read more than once with a non-literal, non-variable actual; no calls, I/O or buffer operations in the **callee body**. Actual arguments may still access buffers or call other functions. Expansion shares the existing per-caller budget (2,400 original nodes plus charged binding overhead) and nesting guard. Other optimization levels and the existing Vulkan path are unchanged. This is not full SSA or blanket inlining. [LLVM's inliner](https://llvm.org/doxygen/InlineFunction_8cpp_source.html) maps parameters to already computed caller values; [GCC's GIMPLE operand design](https://gcc.gnu.org/onlinedocs/gcc-16.1.0/gccint/Operands.html) likewise separates computations using temporaries. Niral uses its own typed locals to obtain that single-evaluation property.

## Results

One logical CPU per program. Two warmup rounds, then 36 interleaved paired rounds on CPU 8; another 36 with reversed contender order on CPU 5. The only Niral build difference is `--no-bind-reused-args` (old) vs the new native default. All five disabled binaries were independently checked against the previous compiler checkout. Columns contain medians; paired percentages are medians of within-round ratios, not ratios of the displayed medians. [CPU 8 raw data](../benchmarks/bound-inlining/primary.json) · [CPU 5 repeat](../benchmarks/bound-inlining/repeat.json).

| Time measured | CPU 8: old → new | CPU 5: old → new | Paired result |
|---|---:|---:|---|
| Volume: ms per post-first offscreen frame | 25.16 → 18.03 | 25.12 → 17.76 | 29% / 29% less time |
| Same six-frame volume process: total ms | 151.16 → 109.32 | 153.04 → 107.91 | Includes startup and I/O |
| NASA grayscale central-difference gradient: ms/process | 4.16 → 3.64 | 4.57 → 4.05 | 12% / 10% less time |

For volume, each process renders six deterministic poses; the post-first figure times the remaining five resident frames, not presentation to a display. New native Niral reaches **55–56 equivalent offscreen frames/s** instead of about 40. **C++ (7.85 / 7.92 ms) and Rust (8.94 / 8.85 ms) are both still faster** in the same two single-CPU trials. This is not hardware GPU FPS, a SIMD speedup, or a language-wide ranking.

The [gradient](../benchmarks/bound-inlining/gradient.nr) is a new, deliberately chosen non-graphics-engine example of the same pattern: it squares two computed integer differences from checked NASA image bytes. All 587,776 output bytes matched an independent oracle including the border. The existing Flight Helmet rasterizer (94,722 triangles, three views), sphere/floor ray tracer (230,400 pixels), and NASA RGBA grayscale program had **no eligible new call sites**. Their executables were byte-identical with the pass on or off, so differences in their run times are noise, not wins or regressions.

Validation covered 221,184 volume pixels per implementation (six frames, independent integer geometry), all three views of the real helmet plus small and wide brute-force pixel/depth fixtures, all ray pixels and complete image buffers. Focused tests cover nested/trapping/effectful and unused actuals, packed AST input, integer wraparound, signed zero, subnormal, NaN and infinity. [Verification](../benchmarks/bound-inlining/verification.json) includes prior native outputs, unchanged Vulkan shader hashes, full suite and the native self-rebuild.

## Reproduce

Use Linux x86-64, Python and Pillow, C/C++, Rust, and the pinned Blue Marble JPEG and Flight Helmet GLTF/bin from [the existing real-input harness](../benchmarks/real-world/bench_real.py). Place them in a directory as `blue-marble.jpg`, `FlightHelmet.gltf` and `FlightHelmet.bin`. Choose two CPUs permitted by your affinity mask. To also verify against the previous compiler, check out `6b315dc4aab9cceba1c49ed0820edb115ef15aeb` separately:

```sh
python3 benchmarks/bound-inlining/bench_bindings.py fixtures --baseline ../niral-previous --cpu 8 --rounds 36 --output primary.json
python3 benchmarks/bound-inlining/bench_bindings.py fixtures --baseline ../niral-previous --cpu 5 --rounds 36 --reverse-order --output repeat.json
python3 niral.py opt-report benchmarks/volume-rays/volume.nr -O 3
python3 -m unittest discover -s tests -p test_value_bindings.py -v
```

A next question is why Niral still takes about twice Rust's time on this scene. Compare the remaining loop's scalar/SIMD scheduling and register pressure before choosing another pass; this experiment did not establish the size of either cost.
