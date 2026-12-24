# Bounded floating-point kernels on the CPU and Vulkan

**One Niral function can now run the same bounded loop and floating-point calculation in native CPU workers or on a Vulkan compute device.** The example below casts rays through two density volumes. There is no ray, fog, sphere or image opcode: those are ordinary Niral functions, arithmetic, comparisons and loops.

To view the exact 256×144 projection of the overlapping warm and cool volumes, use the benchmark’s optional `--preview frame.png` below.

## What the compiler gained

Niral already parses source and the packed format into the same checked, typed tree. That tree is the shared high-level intermediate representation. For an x23 map, the compiler follows the callable helper graph from that tree, rejects side effects/recursion, and [proves the numeric ranges and loop bounds](../kernel_ranges.py) before native CPU code generation or Vulkan lowering. The entry remains `(i64 index, i64 zero-extended-u32 value, i64 seed) -> i64`. The output cell keeps the low 32 bits. The native scalar/worker ABI, source grammar and packed opcodes are unchanged.

- **Structured loops.** A supported loop immediately follows declaration of its fresh counter with a nonnegative literal. It compares that counter with a literal using `<`, has 0–256 iterations, and has exactly one counter update, the final unguarded `counter=counter+1`. Neither a nested branch nor a nested loop may change that same counter. Nested independently bounded loops and ordinary branches/returns are supported. A separate 100,000-visit verification budget limits nested loops and expanded helper calls; it is not a wall-clock deadline. The proof tracks state across iterations; the emitted shader has a real SPIR-V loop rather than 256 copies. Ordinary integer-only native CPU workers retain their previous, more permissive loop contract.
- **Exact bounded floats, not a new f32 type.** The actual shader uses `OpTypeFloat 64` and needs [shaderFloat64](https://docs.vulkan.org/refpages/latest/refpages/source/VkPhysicalDeviceFeatures.html) when its compiled module actually uses Float64. Integer-only modules do not enable that feature. Checked casts, local/helper values, negation, comparisons, addition, subtraction and multiplication are supported. Division by a positive binary power-of-two literal with a normal reciprocal lowers to an exact multiply. Integer div/rem still require a positive integer literal and preserve signed Niral semantics, including negative seeds and INT64_MIN. Float arithmetic instructions are marked `NoContraction`; there is no f32 lowering, fast-math decoration, or FMA substitution.
- **Why conservative?** Vulkan's [SPIR-V precision rules](https://docs.vulkan.org/spec/latest/appendices/spirvenv.html#spirvenv-precision-operation) do not justify treating an arbitrary shader's division, denormals or rounding as interchangeable with CPU f64. The proof tracks integer intervals and a power-of-two grid for each float. It accepts only results that would already be exact and normal (or zero) even at the portable single-precision accuracy floor: at most 24 significant bits in the proved scaled integer, with bounded exponent. The storage/instruction width stays **64 bits**. Casts to i64 are checked before truncation. Signed zero cannot affect a visible result in this subset: there is no float bit observer, division by variable zero or float output. Wrap-prone integer arithmetic widens to a full signed range, not a falsely narrow proof.
- **A real restriction.** A dyadic such as `0.125` can be used directly. A general `0.1`, `sqrt`, variable floating division, subnormal, range-uncertain conversion or expression that might require rounding is rejected, **not** evaluated at lower precision. A full u32 converted to float may therefore be refused; a bounded channel such as `d($1%256)` works. Some otherwise safe kernels will be rejected. Helpers shared with x21/x22 still must honor those maps' integer-only contracts. Existing native scalar Niral float programs outside worker callbacks are unaffected.
- The other boundaries have not changed. One output per immutable input cell, no device pointers or mutable shared buffers, canonical x23 span/alias checks. CPU and Vulkan are explicitly selected backends. There is no transparent whole-program offload, GPU ray-tracing extension, or claim that this runs arbitrary shaders.

## The scene and checks

[Source in Niral](../benchmarks/volume-rays/volume.nr). A 256×144 orthographic camera casts one oblique ray per pixel and samples 48 depth positions through a sphere and an anisotropic ellipsoid. Each positive sample density contributes to the corresponding emissive color; the final components are clamped to 8 bits. The signed seed moves the two volumes, and a small background term comes from the immutable input. One frame takes **1,769,472 sample positions**, with two density evaluations per position. This is a small sampled volume renderer, not a Monte Carlo path tracer, physically based multiple scattering, Minecraft, or a hardware ray-tracing test.

The [independent oracle](../benchmarks/volume-rays/bench_volume.py) reconstructs the geometry entirely in **integer units of 1/1024**, without calling the Niral expression evaluator or using its floating computation. [C++](../benchmarks/volume-rays/volume.cpp) and [Rust](../benchmarks/volume-rays/volume.rs) independently implement the same binary64 scene. At six camera/volume seeds, including both signed 64-bit extremes, **all 221,184 pixels per implementation** matched the integer oracle exactly (all RGBA channels, zero tolerance). Coverage includes overlap, complete separation, background and samples exactly on each volume's surface. Native Niral was checked at one and eight participants. A separate differential uses zero, 1, 63, 64, 65 and 69 cells, plus unchanged tail bytes. The original source buffer was never modified.

## Offscreen frame throughput, not game or hardware GPU FPS

The figures below are the original GPU-foundation checkpoint. A [subsequent native compiler study](call-value-bindings.md) improved single-worker Niral on the unchanged scene.

Seven randomized interleaved rounds, repeated with a fresh process order. Each process renders six runtime-supplied seeds; figures are the median across rounds of the mean wall time of the five **post-first** frames. These exclude startup and final file I/O. They are not swapchain/display FPS. Niral may start its retained CPU pool on its second call, which is included. The CPU language comparison uses **one worker on the same pinned logical CPU**, the same input and image, Niral -O3, C++ (GCC 14.2, -O3, contraction disabled), and Rust 1.100.1 (-C opt-level=3, no fast math).

| Same single logical CPU | First / repeat ms per frame | Equivalent offscreen frames/s |
|---|---:|---:|
| C++ | 7.43 / 7.80 | 135 / 128 |
| Rust | 8.37 / 8.84 | 119 / 113 |
| Niral native | 24.39 / 23.91 | 41 / 42 |

Niral is **slower than both** on this single-worker scene. For a separate Niral scaling measurement, eight participants on eight allowed logical CPUs took 4.51 / 5.52 ms (222 / 181 equivalent frames/s). Those are not single-core comparisons against Rust or C++.

**Vulkan correctness was verified on software, not a physical GPU.** Mesa llvmpipe (LLVM 19.1.7), reported device type CPU, on the same separate eight-logical-CPU mask, took 2.22 / 2.43 ms per post-first command-record/submit/fence-wait (450 / 412 equivalent offscreen passes/s). The whole *six-frame process* took **62.82 / 65.56 ms**, including about **38.98 / 41.75 ms** for device/pipeline setup; driver caches may already be warm. The C++/Rust implementations here are CPU programs, not shaders on the same adapter. This result is neither measured hardware GPU FPS nor a GPU language comparison. [First raw receipt](../benchmarks/volume-rays/software-receipt.json) · [independent repeat](../benchmarks/volume-rays/software-repeat.json).

## Reproduce or run on a physical GPU

On Linux, install Python 3, Vulkan headers/loader and driver, a C/C++ compiler, Rust, glslangValidator, spirv-val and taskset. Use the supported hardware by default. Nothing external is downloaded:

```sh
python3 benchmarks/volume-rays/bench_volume.py --output hardware.json --preview frame.png
# Optional adapter selection and a second independent order:
python3 benchmarks/volume-rays/bench_volume.py --device 0 --order-seed 44621 --output repeat.json
# Only when intentionally testing CPU/virtual software adapters:
python3 benchmarks/volume-rays/bench_volume.py --allow-software --output software.json
```

For just the Niral shader and native runner, without the Rust/C++/oracle benchmark:

```sh
python3 gpu/build_runner.py benchmarks/volume-rays/volume.nr 2 -o ./volume-vk
./volume-vk --list
truncate -s 147456 cells.u32
./volume-vk cells.u32 fresh-frame.rgba 36864 8
```

The source word influences background grain, so an all-zero input produces a valid image, but not the benchmark receipt's hash. A hardware-only call fails explicitly when no eligible hardware-class device is present. Use the separate normal Niral program for a deliberate CPU fallback. The standalone Vulkan binary requires no Python or shader compiler at runtime.

[Artifact byte comparisons](../benchmarks/volume-rays/compatibility.json) · [full verification](../benchmarks/volume-rays/verification.json). The 28 historical native executables and previous integer-only NASA shader were unchanged; source and packed forms of the new shader emitted identical validated SPIR-V.

**Where to extend this, instead of adding each visual effect by hand:** add reusable typed operations, effect checks and numeric capability proofs to the shared representation, then independently lower and test each backend. A useful next increment would be a clear checked fallback for arithmetic outside this exact fragment, with differential tests for genuinely rounded values, and profiling the slow native scalar loop versus the two CPU references. A physical adapter run is still needed before considering automatic dispatch or hardware speed claims.
