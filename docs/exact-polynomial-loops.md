# Exact polynomial loops in native -O3

Niral can recognize an exact linear or quadratic expression evaluated at successive integer steps and advance it by finite differences. This is a native compiler transformation over typed expressions, not a volume-rendering operation. It also accelerates a quadratic Bézier photo resampler. Neither program needs an annotation, special arithmetic primitive, different source encoding, or fast-math mode.

## What actually changed

The previous volume binary loaded four induction-only values per sample from static tables. A single sample still had to combine the varying x/y inputs, square components, and calculate the two densities. Tuned GCC used a single 32-byte table cursor, where Niral materialized four addresses. On two pinned CPUs, simply shortening table addressing or reserving more floating registers for constants had small or mixed returns; those trials are **not** in the default compiler.

Instead, the compiler proves the two densities are quadratic in the step number for each fixed ray and seed. For any such exact polynomial, let `v = P(0)`, `d = P(1) - P(0)` and `dd = (P(2) - P(1)) - d`. Each iteration consumes `v`, then sets `v += d; d += dd`. A linear polynomial needs only `v += d`. The dynamic initial values are prepared once per loop invocation, not once for the application. They change with the ray and runtime seed.

For the unchanged 256×144, 48-sample volume, the old inner loop occupied 392 bytes and four tables consumed 1,536 bytes of read-only data. The new inner loop is 204 bytes: advancing both densities needs four scalar-register `addsd` instructions total. It still samples **all 1,769,472 positions per frame**, tests the two densities and executes the original checked conversions and integer accumulations. The executable fell from 18,224 to 14,128 bytes including ELF segment rounding. It does not skip empty space or reduce image quality.

## Exactness rather than approximate curve fitting

- Start with a fresh local at 0, a literal `< N` test with 8–64 iterations, and a sole trailing increment by 1. Nested loops, mutations of the counter and unproved bounds are not eligible. Hot candidates must depend both on this counter and on at least one runtime-invariant scalar.
- Track a polynomial degree (at most two) and an integer-endpoint interval on a power-of-two lattice for each operand. A byte read can establish a stored invariant in `[0,255]`; an arbitrary signed integer input cannot be assumed small. Buffer contents, calls or other side effects are never re-read, speculated or lifted. A later write invalidates a scalar fact. Hygienically inlined straight-line helper arguments must all pass the same purity proof.
- Addition/subtraction, multiplication and division by literal powers of two are permitted only when the original floating steps are exact and finite normal/zero in binary64. Checked integer arithmetic in a counter-dependent polynomial must not wrap. Arbitrary input floats, cubic terms, division by three, potential overflow, subnormals or unproved precision leave the original computation in place.
- Prove the interval of `P(j)` on **0 through N+2**, including final unobserved state updates. If all values lie between `-M` and `M` on lattice `2^q`, the first and second differences lie on that lattice too and have magnitudes at most `2M` and `4M`. The implementation checks the conservative bound `8M` fits the 53-bit significand and exponent limits. This covers startup differences and all recurrent intermediate sums. There is no repeated-rounding drift and no removed inexact/overflow exception.
- Exact addition can produce opposite zero signs under different rounding modes. If zero is possible, every use must ignore its sign: numeric comparison or integer/boolean conversion, optionally after negation or a finite literal scale. A raw buffer store/print/return/divisor is not accepted. An expression whose entire proved interval excludes zero can be stored as a raw double.
- New locals are internal to the optimized program. Fixed work and expansion limits cap the number of roots, proof walks, expression nodes and generated recurrences. Independent static-only expressions still go through [induction value tables](induction-value-tables.md). Windows, freestanding, lower optimization levels, native stage1 and the Vulkan shader emitter are untouched.

## Measurements

Previous compiler: `a85f5e7e02cd40b3ab2fd4a41e96d59b979fd5f7`. GCC 14.2, Rust 1.100.1, x86-64, standard scalar source algorithms. Two complete sets of **48 paired rounds**, two warmups per CPU, one worker and one fixed logical CPU. All four contenders rotate through every position and both directions. Volume reports steady time per frame over the last five of six resident frames, not display FPS. The photo result counts only the processing phase; separate wall-time distributions include startup and file I/O.

| Workload / logical CPU | Prior Niral ms | New Niral ms | C++ ms | Rust ms | Paired time reduction |
|---|---:|---:|---:|---:|---:|
| Volume, CPU 8 | 5.367 | 3.319 | 6.894 | 7.922 | 37.8%, 48/48 faster |
| Volume, CPU 5 | 5.546 | 3.383 | 6.961 | 8.091 | 38.2%, 46/48 faster |
| Bézier photo, CPU 8 | 2.188 | 1.825 | 1.395 | 1.754 | 17.1%, 46/48 faster |
| Bézier photo, CPU 5 | 2.343 | 2.029 | 1.685 | 1.943 | 12.9%, 42/48 faster |

**Independent outputs.** Every implementation matched every pixel of six independently computed integer-geometry volume frames (221,184 pixels, including surface boundaries). For the photo, each consecutive three-pixel span of a 384×215 grayscale NASA Blue Marble supplies three Bézier control intensities; the right endpoint isn't duplicated. For each 32-step span an integer oracle evaluates the Bernstein weights over 1,024 without floating point or finite differences. All **1,314,080** output bytes matched. These programs benchmark a CPU volume and grayscale curve resampling, not a complete game or GPU. C++ and Rust still had faster photo compute times.

**Fair tuning controls.** We kept the former hand-tabled C++/Rust controls and wrote the same finite-difference algorithm explicitly in both languages. Thirty balanced rounds per CPU, all five contenders, same six runtime inputs and integer oracle:

| Logical CPU | Niral automatic | C++ hand-tabled | Rust hand-tabled | C++ manual recurrence | Rust manual recurrence |
|---|---:|---:|---:|---:|---:|
| 8 | 3.202 ms | 4.463 ms | 6.927 ms | **2.512 ms** | 4.063 ms |
| 5 | 3.376 ms | 4.790 ms | 7.335 ms | **2.635 ms** | 4.386 ms |

Niral now beats the previously hand-tabled control in this scene; **C++ running the new manual recurrence remains faster**. This does not establish an overall language ranking. Niral's remaining hot loop still includes full float-to-i64 range guards for the branch-local contributions; any future attempt to narrow them must prove value bounds and preserve language traps.

**Costs and controls.** Twenty fresh compiler processes per variant, in alternating order, show median paired build costs of +5.1 ms for volume, +1.9 ms for photo, and −1.0 ms for the unchanged grayscale control (noise, not a speedup claim). The new photo ELF remains 13,480 bytes. With `--no-polynomial-loops`, all 40 CPU outputs tested are byte-for-byte the actual previous compiler's executables. With the new pass on, 38 controls remain identical; only the volume and new Bézier case change. Both shaders are byte-identical and pass SPIR-V validation. The 79,227-byte stage1 compiler rebuilt twice from source and from its canonical packed AST with the same SHA-256. No physical GPU or Windows runtime timing was taken.

## Reproduce or inspect

```sh
python3 niral.py opt-report benchmarks/volume-rays/volume.nr -O3
python3 niral.py build benchmarks/volume-rays/volume.nr -O3 --no-polynomial-loops -o /tmp/previous-volume
python3 -m unittest discover -s tests -p 'test_polynomial_loops.py' -v
python3 -m unittest discover -s tests -v
python3 benchmarks/polynomial-loops/bench.py --cpu 8 --rounds 48 --baseline ../previous --fixture /path/to/blue-marble.jpg --output cpu8.json
python3 benchmarks/polynomial-loops/bench.py --cpu 5 --rounds 48 --reverse-order --baseline ../previous --fixture /path/to/blue-marble.jpg --output cpu5.json
python3 benchmarks/polynomial-loops/tuned_controls.py --cpus 8 5 --rounds 30 --output tuned-controls.json
python3 benchmarks/polynomial-loops/verify.py --baseline ../previous --output verification.json
python3 benchmarks/polynomial-loops/compile_cost.py --cpu 6 --output compile-cost.json
```

Use CPU IDs allowed on the host; enable `NIRAL_TEST_VULKAN_VALIDATION=1` with the Khronos layer and Vulkan/SPIR-V tools installed to exercise the optional validation checks. Raw [CPU 8](../benchmarks/polynomial-loops/cpu8.json), [CPU 5](../benchmarks/polynomial-loops/cpu5.json), [explicit tuning](../benchmarks/polynomial-loops/tuned-controls.json), [compile cost](../benchmarks/polynomial-loops/compile-cost.json), and [binary compatibility](../benchmarks/polynomial-loops/verification.json) receipts are included.
