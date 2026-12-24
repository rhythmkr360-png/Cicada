# Move unchanging integer bounds out of loops

Previously, building `while i < width - 1` at native `-O3` could subtract one from the same width at every iteration. The compiler now computes the bound immediately before the loop and compares against that value. When entering such a loop, it can also calculate an invariant integer product in the body once: for example, when columns change but the row and width do not, `row * width` is the same for every column. None of this requires a new source feature, a particular function ID, a known picture size, or annotations.

## Where this applies

* Normal Linux x86-64 native `-O3` only. The condition must be a scalar comparison with an immediate operand of the form `local +/-/* local-or-integer` (literal/local may occur in either order). The operands must already be defined and not changed by the condition or body. This includes writes in inlined calls, both sides of branches, and nested loops. Declaring the same numeric slot ID is treated as a write as well.
* Eligible bounds are cached in a fresh local before that loop. Identical uses can reuse it. The pass may also move a local-times-local product in the immediate body. A nested loop gets its own preheader: if an outer loop changes a row index, its product is recalculated on the next row. Four new locals per loop, 16 per function, and fixed tree-analysis budgets limit register and compilation pressure.
* Only wrapping i64 add, subtract and multiply of leaves may be moved. They have no effects and cannot trap on overflow, so computing a value even when the loop never executes is safe. The pass **does not move any buffer access, function or runtime call, division, conversion, floating operation, or print**. It does not carry range facts learned inside the loop to a preheader. No bounds or handle checks are dropped.
* A recognized checked-buffer span already computes an end cursor. It is deliberately left alone. Moving products alone or freely hoisting all invariant adds/multiplies also changed mesh code without a reproducible mesh improvement in screening. The narrower default preserves that code exactly. This is not full SSA LICM, arbitrary load motion, or a vectorizer.
* `--no-hoist-loop-values` restores previous code generation in `build`, `run`, `test`, and `opt-report`. No source/packed format change; the C backend, other optimization levels, Windows, freestanding Linux, stage1 and shader emitter are untouched.

## What changed in emitted code?

In the NASA edge filter, the innermost loop used to contain three static `imul` instructions, one for the row start and two for the squared differences. It now has only the two squares. On the measured 1024×574 image the row product goes from **584,584 evaluations to 572**, one per interior row. The closing comparison is now a `cmp` and conditional jump instead of a width load, subtraction, moves, comparison and jump. The right/left/up/down byte loads still have their original checks.

The design follows the principle behind [LLVM's loop invariant code motion](https://llvm.org/docs/Passes.html#licm-loop-invariant-code-motion) and [GCC's tree loop optimizer](https://gcc.gnu.org/onlinedocs/gcc/Optimize-Options.html#index-ftree-loop-im). Their optimizers go further. For the enclosed equivalent edge filters, Rust 1.100.1 prepared row limits and advanced row bases outside the scalar pixel loop; its checked neighbor accesses are still present in the assembly. GCC 14.2.0 produced both packed SSE2 pixel arithmetic (including `pmullw`) and scalar cleanup. Niral does not generate that vectorized image loop.

## Verified on two pinned logical CPUs

Each trial used two warmups and 48 balanced, interleaved measured rounds. The repeat changed CPU and reversed starting order. Timings are wall milliseconds including process launch, input and result checksum, but excluding writing the output file. Improvements below use the **median of within-round candidate/old ratios**, not a ratio of the two unpaired medians. Each opt-out binary was compared directly to the previous compiler's binary.

| Workload | CPU | Previous → new Niral (ms) | Paired time saved | Comparators (ms) |
|---|---:|---:|---:|---|
| Edge energy, NASA Blue Marble | 8 | 6.053 → 5.832 | 4.1% | C++ 3.207, Rust 3.732 |
| Edge energy, NASA Blue Marble | 5 | 3.843 → 3.759 | 5.2% | C++ 2.568, Rust 3.261 |
| Byte-pattern scan, Khronos Flight Helmet binary | 8 | 17.969 → 16.714 | 6.5% | Previous Niral |
| Byte-pattern scan, Khronos Flight Helmet binary | 5 | 18.657 → 17.495 | 6.7% | Previous Niral |

The unchanged edge-filter program produced all **587,776** output bytes exactly in Niral, C++ and Rust against a Python oracle; candidate was quicker in 61/96 pairs. These are separately written implementations with different bounds/runtime strategies, not proof of language-wide speed. A separate, ordinary file search accepts any nonempty byte pattern: on the genuine 3,227,148-byte Khronos asset it found **55,276** starts of the four bytes `00 00 80 3f` (not a count of semantic glTF fields). Every byte of the result mask matched Python's overlapping `bytes.find` oracle, and candidate was quicker in 83/96 pairs.

The sphere/floor ray tracer, volume ray marcher, NASA grayscale, NASA row-exposure and Khronos mesh/terrain renderer all produced **byte-identical executables** with this pass on and off. The terrain rasterizer uses the same executable as the helmet and matched Rust on all 768,000 color/depth words. Measurement differences on identical executables are noise, not speed gains. The 28 historical native artifacts, integer/volume SPIR-V and self-host stage1 stayed byte-identical. No physical GPU or Android/Windows performance was measured.

[Primary raw data](../benchmarks/loop-values/primary.json) · [repeat](../benchmarks/loop-values/repeat.json) · [verification](../benchmarks/loop-values/verification.json).

## Reproduce

Use the Linux setup and pinned NASA/Khronos inputs from [real-world benchmarks](../benchmarks/real-world/README.md). The Python harness needs Pillow, a C/C++ compiler and Rust; the full shader tests additionally need Vulkan tools. Replace the CPU IDs with two allowed logical CPUs on your machine and use a separate checkout of `d88ec5572d110a5837df30004570d6b4e69bc0c9` for the direct previous-compiler check.

```sh
python3 benchmarks/bound-inlining/bench_bindings.py fixtures --study loop-values --baseline ../niral-previous --cpu 8 --rounds 48 --output primary.json
python3 benchmarks/bound-inlining/bench_bindings.py fixtures --study loop-values --baseline ../niral-previous --cpu 5 --rounds 48 --reverse-order --output repeat.json
python3 -m unittest discover -s tests -q
python3 bootstrap/verify_stage1.py
python3 benchmarks/volume-rays/verify_compat.py --baseline ../niral-previous --output compat.json
```
