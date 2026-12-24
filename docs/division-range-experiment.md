# Experimental proof-guided integer division

`--prove-division-ranges` enables an opt-in pass for the normal Linux x64
native backend at `-O2` or `-O3`. It reasons about intervals at each
division site. A proven nonzero denominator lets it omit the zero test;
proof that the signed overflow case is impossible lets it omit that check.
It emits unsigned 16- or 32-bit division only when the **full width** of both
values fits that width. If proof is unavailable it retains the usual signed
instructions and required traps. The original 32-bit experiment is recorded
below; see [register promotion and 16-bit division](rgba-registers-and-width.md)
and [quotient reuse](rgba-quotient-reuse.md) for later results. There is no runtime width guess
and no change to Niral syntax, packed AST, or default behavior.

```sh
python3 niral.py opt-report benchmarks/alpha/unpremultiply.nr --prove-division-ranges
python3 benchmarks/alpha/bench_alpha.py --runs 36
```

## A real kernel where it helps

The benchmark converts premultiplied 8-bit RGBA to straight alpha. Each
generated color channel is no greater than its alpha; zero-alpha pixels
stay zero. The source divides by the per-pixel alpha. Checked byte reads
and the nonzero branch prove the three quotient sites can use the narrower
instruction. Both compiled executables must match an independent Python
reference byte for byte before timing. Timed samples include process startup,
input reading, conversion and checksum. They exclude builds, data generation,
verification and file output.

| Frame | Classic median | Proof median | Paired median reduction | Proof faster | Data |
|---|---:|---:|---:|---:|---|
| 1024×1024 | 12.69 ms | 11.64 ms | 8.0% | 26/36 | [JSON](../benchmarks/alpha/results-1024x1024.json) |
| 640×360 | 2.82 ms | 2.66 ms | 4.5% | 26/36 | [JSON](../benchmarks/alpha/results-640x360.json) |

The proof is conditional on actual operand bounds, not a reason to expect a
win everywhere. An earlier terrain trial of the proof candidates showed no
consistent speedup and left 64-bit division in its hot loop. The experimental
pass is off by default for that reason. These timings compare two Niral builds,
not Niral against Rust.
