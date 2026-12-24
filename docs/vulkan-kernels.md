# Run a Niral x23 kernel on Vulkan (experimental)

For the separate vertex/fragment graphics pipeline, see the [Cicada Vulkan mesh scene](vulkan-mesh-scene.md).

Previously accepted CPU programs still generate the same native executables. The separate `gpu-kernel` command compiles **one actual Niral function referenced by x23** into a Vulkan compute shader. It works from Niral source or the packed AST. A small native Linux runner embeds the validated shader and submits it to Vulkan; it does **not** translate the entire host program, automatically offload loops, or silently run a CPU fallback.

**Tested here:** real Vulkan command submission and exact results on **Mesa llvmpipe, a software CPU adapter**. This machine had no hardware GPU exposed. No physical GPU speed or device compatibility claim has been verified. For the newer counted-loop and floating-point workload, see [two-volume ray marching and matched CPU comparisons](bounded-volume-kernels.md).

## Try it on a physical GPU

On a little-endian Linux host, use a supported Vulkan driver/loader, Vulkan headers, a C11 compiler, Python 3 for the build, `glslangValidator`, and `spirv-val`. Build-time shader tools and Python are **not needed by the resulting executable**. The adapter must expose Vulkan ≥1.1, a compute queue, `shaderInt64`, and host-visible memory suitable for two storage buffers. Hardware-only mode admits devices reported by Vulkan as integrated or discrete GPUs; this is driver-reported classification, not a vendor-specific guarantee.

```sh
# @2 is the same desaturation kernel used by the native CPU benchmark.
python3 gpu/build_runner.py benchmarks/compact-input/image.nr 2 -o ./niral-image-vk
./niral-image-vk --list

# Three packed RGBA8 pixels; 256 means full desaturation in this kernel.
printf '\377\000\144\007\001\002\003\004\000\000\000\377' > input.rgba
./niral-image-vk input.rgba new-output.rgba 3 256
od -An -tx1 new-output.rgba
# 58 58 58 07  02 02 02 04  00 00 00 ff
```

The output path must **not** already exist. Add `--device N` to choose an index from `--list`. A failed hardware-only run exits nonzero without writing a result. For a deliberate software test, add `--allow-software`; confirm the reported device type instead of assuming you ran on hardware. Use the ordinary CPU backend explicitly with `python3 niral.py build your-program.nr -O 3 -o app` when Vulkan or shaderInt64 is unavailable. That runs the Niral program's *own* host entry, not the GPU runner's CLI.

To inspect the converted program:

```sh
python3 niral.py gpu-kernel benchmarks/compact-input/image.nr 2 --format glsl -o image.comp
python3 niral.py gpu-kernel benchmarks/compact-input/image.nr 2 -o image.spv
spirv-val --target-env vulkan1.1 image.spv
```

GLSL generation needs no external shader tools. SPIR-V and C-header outputs require successful compilation **and validation**. The native wrapper embeds only that fixed-ABI shader at build time; it does not accept arbitrary external SPIR-V at execution.

## What is preserved, what is not supported

- The compiler reuses the [x23 kernel’s typed, pre-optimization transitive purity checks](compact-input-map.md). It lowers its Niral declarations, assignments, branches, returns, integer/boolean casts, comparisons, arithmetic, and acyclic helper functions; it now accepts [proved, statically counted loops and exact bounded floating-point operations](bounded-volume-kernels.md), rejecting unbounded loops and unproved casts/precision. Resource limits restrict expanded AST size, function count, call depth and loop verification work. The Niral host entry may still do I/O or loop; it is **not** emitted as shader code.
- Niral integers remain **64-bit**, not approximate floats or silently narrowed u32s. The shader uses unsigned 64-bit bit patterns for wrapping add/subtract/multiply/negation. Signed comparisons flip the sign bit before unsigned comparison. Div/rem by permitted positive constants use unsigned magnitude and sign restoration, including INT64_MIN: quotient truncates toward zero, negative remainders match the native CPU. Only the two documented x23 boundary conversions occur: an unsigned input cell becomes a zero-extended i64, and the final return retains its low 32 bits.
- The host checks count (0–16,777,216) and all source/output spans **before submission**. The shader receives one read-only source binding and one disjoint write-only output binding. A bounds guard protects the last partially populated 64-invocation workgroup. Large maps split into multiple dispatches subject to the device limit and a portable 65,535-group cap, using a pushed base index. No kernel-visible pointers, atomics, mutable shared input, neighbor reads or side effects.
- `runner [--initial TEMPLATE] INPUT NEW_OUTPUT COUNT SEED [SEED ...]` accepts 1–64 signed i64 seeds. Each pass reads the **same** immutable input and overwrites the output prefix. Default output length is `4*count`. With a separate original-output template, bytes after that prefix are untouched, including an incomplete four-byte suffix. Source and template must be distinct regular files, even at zero count; hard-link aliases are rejected. A zero count submits no dispatches. Source and template are never modified.
- The native runner selects a compute queue, checks [shaderInt64](https://docs.vulkan.org/refpages/latest/refpages/source/VkPhysicalDeviceFeatures.html), enables it on the logical device (and shaderFloat64 only if the embedded SPIR-V requires it), uses distinct mapped storage buffers and observes [Vulkan memory ordering](https://docs.vulkan.org/guide/latest/synchronization_examples.html). Noncoherent memory is explicitly flushed/invalidated. It fences each submitted pass, allows multiple non-overlapping [dispatches](https://docs.vulkan.org/refpages/latest/refpages/source/vkCmdDispatch.html) per pass, and reads back after the final compute→host barrier. This deliberately simple prototype uses mapped buffers; it is not a device-local staging/DMA implementation or a mobile/WGSL backend.

## Verification and timing

The [test driver](../benchmarks/gpu-x23/verify_image.py) builds the original Niral image kernel and its ordinary native CPU program. For [NASA's pinned Blue Marble image](https://science.nasa.gov/svs/blue-marble-2002/), full **1024×574 RGBA frames** matched an independent byte-wise oracle at **each of eight blend strengths**: 4,702,208 pixel comparisons, including alpha. The final batch matched the native eight-participant CPU implementation byte-for-byte. Final SHA-256: `f20dd84faa8c400591a308466c8fa8d66a323ff3d049ae48e631f7cdfe6a1e87`. The original input was unchanged.

```sh
curl -fLsS 'https://assets.science.nasa.gov/content/dam/science/cds/svs/a030000/a030600/a030614/blue_marble_modis_north_america_print.jpg' -o blue-marble.jpg
# Hardware-only by default. Add --allow-software only for an intentional software run.
python3 benchmarks/gpu-x23/verify_image.py blue-marble.jpg --rounds 5 --output hardware.json
python3 -m unittest discover -s tests -p test_gpu_kernel.py -v
```

[Software-adapter receipt](../benchmarks/gpu-x23/software-receipt.json) records the selected adapter, SPIR-V/tool hashes, separate timings, and one hash per oracle-matched frame. On **llvmpipe LLVM 19.1.7 (CPU)** the five-run medians were 32.60 ms for device/pipeline setup, 0.96 ms to copy input to mapped memory, 1.13 ms per recorded/submitted/waited pass, 0.62 ms for mapped readback and **48.08 ms end to end** for the eight-pass process. These are host wall times with a potentially warm driver cache, **not GPU timestamp queries, PCIe bandwidth measurements or physical GPU benchmarks**. The earlier CPU benchmark has different timing boundaries and is not a speedup denominator.

[Original integer-only milestone QA and compatibility receipt](../benchmarks/gpu-x23/verification.json): **185 tests passed**, 28 existing CPU executables matched the prior compiler byte-for-byte, and the 79,227-byte native compiler reproduced exactly. New tests cover signed arithmetic/overflow differentials, zero/partial workgroups, immutable source/tails, short buffers and alias rejection, and a 4,194,243-cell case spanning multiple Vulkan dispatches. Tests also cover packed/source artifact identity, unsafe or unsupported kernels, compiler/validator absence and hardware-only refusal. Three repeated Khronos-validation-layer runs exited cleanly without reported validation errors or warnings. Set `NIRAL_TEST_VULKAN_VALIDATION=1` to run the layer-specific teardown test with that layer installed. Optional dispatch tests clearly skip if a Vulkan toolchain or suitable driver isn't installed.

**Next useful test:** run the same pinned workload on a physical integrated or discrete GPU and compare an equivalent resident-data and end-to-end CPU baseline, reporting driver/adapter, transfer cost and warm/cold pipeline creation. Only after that evidence would automatic selection, API integration or device-local staging be justified. Supporting devices without shaderInt64 needs explicit semantic analysis or a correct emulation path, not replacing 64-bit Niral arithmetic with 32-bit shader arithmetic.
