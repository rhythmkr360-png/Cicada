# RGBA: keeping addresses in registers and proving 16-bit division

The preceding [strided record pass](rgba-cross-language.md) moved range checks
out of the pixel loop. Disassembling the same image conversion in Rust 1.100.1
showed two remaining differences: Rust kept the address and offset in registers
and emitted three unsigned 16-bit divides per nontransparent pixel. Niral
reloaded the address for each access and used unsigned 32-bit divides even when
both operands fit in 16 bits. The address optimization uses x86 indexed loads
and stores, a general approach also used by
[LLVM's loop strength reduction](https://llvm.org/doxygen/LoopStrengthReduce_8cpp_source.html).

- At Linux x64 `-O3`, Niral can keep a proved buffer base in a volatile register
  through the loop. Calls and other potentially invalidating operations are
  excluded. Loops with print may call libc, so they use the frame-based path.
  The byte offset uses an existing local register if available. Complete
  extent guards and individual byte-store value checks still apply.
- With the existing opt-in `--prove-division-ranges` flag, the compiler may
  emit a 16-bit divide or remainder when **both full operands** are proven
  in 0–65,535. It keeps the existing zero-divisor trap unless a separate fact
  rules zero out. Larger operands stay on 32- or 64-bit paths as appropriate.
  The quotient or remainder is still the ordinary Niral i64 value.

Neither change requires a source, grammar or packed-format change. Byte-for-byte
verification on the timed input and every valid alpha/channel pair succeeded;
regressions also check nested stores, wide records, the fallback's traps, 65,535
versus 65,536, and division and remainder by zero. All 134 tests passed and
the shipped bootstrap reproduced exactly.

## Same-source comparison

The baseline is historical revision `af6a8ec` (not present in this public snapshot)
with the same `-O3 --prove-division-ranges` flags. Single logical CPU on an AMD
EPYC 9V74, 40 interleaved samples per row. Each time includes process startup,
file read, conversion and checksum. These are overall medians in milliseconds;
the final column is the median of per-round reductions against prior Niral.

| Input | Prior Niral | New Niral | C | Rust | Paired reduction |
|---|---:|---:|---:|---:|---:|
| [640×360](../benchmarks/alpha/registers-640x360.json) | 3.19 | 2.81 | 2.59 | 2.55 | 14.2% |
| [1024×1024](../benchmarks/alpha/registers-1024x1024.json) | 9.93 | 8.43 | 9.38 | 8.14 | 16.9% |
| [1536×1024](../benchmarks/alpha/registers-1536x1024.json) | 18.18 | 15.35 | 13.60 | 13.23 | 15.9% |
| [1536×1024, seed 307](../benchmarks/alpha/registers-1536x1024-seed307.json) | 13.55 | 11.21 | 13.19 | 11.02 | 14.9% |

Rust kept the lower median in all four comparisons. The register-only trial
was smaller and noisier than the two changes combined. A separate
[terrain check](../benchmarks/terrain/results-register-buffer-base.json)
used default `-O3` with division proof off. All 1,728,000 color/depth samples
matched; paired runs were 3.8% shorter in that check, not evidence of a
comparable gain across 3D workloads.

The next difference in the generated pixel loop is that Rust computes
`alpha / 2` once. Niral still emits signed-adjustment code and recomputes it
for each channel. That is a candidate for range-informed simplification and
local common-subexpression elimination, not a measured gain in this patch.
