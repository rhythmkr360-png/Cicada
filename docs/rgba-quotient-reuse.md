# Reuse loop-local integer quotients

The [previous RGBA change](rgba-registers-and-width.md) matched Rust's 16-bit
divide instructions and register-based buffer addressing. Rust also computed
`alpha / 2` once per pixel, whereas Niral recomputed it for all three channels
and emitted signed rounding adjustments each time. LLVM's
[EarlyCSE](https://github.com/llvm/llvm-project/blob/main/llvm/lib/Transforms/Scalar/EarlyCSE.cpp)
is a broader example of eliminating redundant expressions. Niral now handles
this smaller case directly in its typed tree.

With the existing `--prove-division-ranges` flag, Linux x64 `-O3` reuses a
local's quotient or remainder by a positive power of two if it appears at
least three times in a straight-line part of a loop. An assignment to the
operand starts a new group. Control flow and inline boundaries do not share
cached values, and expressions that read buffers or can trap are never
cached. Separately, at `-O2` or `-O3`, a proven nonnegative dividend lets the
compiler use a plain shift for applicable positive constant divisions.

No source edits are needed. The default RGBA binary is byte-identical to the
previous version when the flag is omitted. Disassembly of the optimized pixel
loop confirms one shift for `alpha / 2` and three 16-bit dynamic divides;
byte stores still check their values. Both paths of the checked loop are
generated, so the binary contains another copy for the fallback. Tests cover
signed values, mutations, branches, inlining, and trap order. All 136 tests
passed and the shipped bootstrap reproduced byte-for-byte.

## Timings

Same image, input/output formats and integer rounding in Niral, C and Rust.
Each test first compares every output byte against independent Python, including
all 32,896 valid alpha/channel pairs. Forty interleaved rounds per row, pinned
to one logical AMD EPYC 9V74 CPU, GCC 14.2.0 and Rust 1.100.1. Time includes
startup, input read, conversion and checksum. The prior compiler is
historical revision `656486b` (not present in this public snapshot)
with the same `-O3 --prove-division-ranges` flags. Times below are medians in
milliseconds; percentages use same-round time ratios.

| Fixture | Prior Niral | New Niral | C | Rust | Reduction vs prior Niral |
|---|---:|---:|---:|---:|---:|
| [640×360](../benchmarks/alpha/reuse-640x360-seed17.json) | 3.07 | 2.62 | 2.83 | 2.81 | 14.6% |
| [1024×1024](../benchmarks/alpha/reuse-1024x1024-seed17.json) | 11.47 | 9.04 | 9.78 | 9.80 | 20.5% |
| [1536×1024](../benchmarks/alpha/reuse-1536x1024-seed17.json) | 16.30 | 13.26 | 14.05 | 13.81 | 18.1% |
| [1536×1024, seed 307](../benchmarks/alpha/reuse-1536x1024-seed307.json) | 16.05 | 13.04 | 14.57 | 13.60 | 17.3% |

A [50-round repeat](../benchmarks/alpha/reuse-1536x1024-seed307-repeat.json)
on a different logical CPU put Niral at 12.54 ms, Rust at 13.39 ms and C at
13.92 ms, with a 19.8% paired reduction versus prior Niral.

These results apply to one conversion, not the languages in general. The
changes are measured together; the percentages do not isolate their individual
contributions. The next visible bottleneck is register pressure: on this
build the hot loop still reloads one channel and its running checksum from
the stack.

```sh
python3 benchmarks/alpha/bench_alpha.py --width 1536 --height 1024 --seed 307 \
  --runs 40 --compare-languages --reference-niral PREVIOUS_CHECKOUT/niral.py
```
