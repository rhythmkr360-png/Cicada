# RGBA8: learn from fixed-size Rust slices

This benchmark converts premultiplied RGBA bytes to straight alpha using the
same integer rounding in all three languages. It is a two-dimensional image
kernel, separate from ray tracing and terrain.

**Rust's approach.** Each mutable pixel is a fixed-width array obtained from
[`as_chunks_mut::<4>()`](https://doc.rust-lang.org/std/primitive.slice.html#method.as_chunks_mut).
A caller checks the remainder once; the four constant indices within each
pixel are known in bounds. The C version uses the same explicit four-byte
stride and rejects lengths with a partial pixel. Both check that converted
channels fit in a byte. No unsafe Rust is needed.

**Niral's implementation.** The Linux x64 `-O3` backend now recognizes
ordinary loops with power-of-two strides of 1–16 bytes and constant record
offsets. It proves every access fits within its record, then validates the
whole range once before the fast loop. It falls back to the original checked
operations if the guard cannot prove a full range. No slice declaration,
unchecked user pointer, source change or packed-format change is required.
Byte-store value checks still run, and invalid spans preserve the original
order of writes and traps. This is analogous to the wide-range guard idea
in [LLVM loop predication](https://llvm.org/doxygen/LoopPredication_8cpp_source.html),
not a claim that Rust used that specific pass in these binaries.

## Verification and timing

All runs match independent Python byte-for-byte on the same image and on an
exhaustive fixture containing every valid `(alpha, channel)` pair (32,896
pixels). The injected write, bounds, unaligned records, zero trip and signed
overflow tests check that the compiler can fall back without changing
behavior. A timed sample includes startup, reading the shared file, color
conversion and the same checksum. It excludes file writes, validation,
compilation and input generation. It is end-to-end latency, not an isolated
instruction benchmark. Invalid-input diagnostics are not compared across
languages.

```sh
python3 benchmarks/alpha/bench_alpha.py --compare-languages --runs 30
# Add --reference-niral PATH/TO/niral.py to benchmark a prior checkout.
```

One pinned logical CPU on AMD EPYC 9V74, 30 balanced interleaved rounds per
size, GCC 14.2.0, Rust 1.100.1, baseline x86-64. Both Niral columns enable the
same experimental division-proof flag; the new compiler additionally proves
the strided pixel loop. Time columns are overall medians in ms; the last
number is one minus the median of same-round ratios.

| Frame | Prior Niral | Strided Niral | C | Rust | Niral paired reduction | Raw data |
|---|---:|---:|---:|---:|---:|---|
| 640×360 | 4.44 | 3.62 | 2.73 | 2.95 | 18.1% | [JSON](../benchmarks/alpha/languages-640x360.json) |
| 1024×1024 | 12.90 | 10.95 | 10.32 | 9.25 | 16.9% | [JSON](../benchmarks/alpha/languages-1024x1024.json) |
| 1536×1024 | 16.96 | 14.58 | 14.45 | 11.52 | 15.9% | [JSON](../benchmarks/alpha/languages-1536x1024.json) |

The affine loop pass narrows the gap. Niral was still slower than Rust by median at each
recorded size and near C at the largest size. The primary improvement is
getting the fixed-size-record benefit from the existing Niral loop while
retaining checks on the fallback path. It is not evidence of a language-wide
performance advantage. An experimental one-division reciprocal rewrite
also preserved bytes but was slower in paired runs, so it was not kept.
