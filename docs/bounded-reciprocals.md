# Exact short integer reciprocals in the Star Thought compiler

The optimizing direct x86-64 backend can turn division and remainder by a
positive odd or non-power-of-two constant into a shorter multiplication and
shift when it proves an integer dividend is sufficiently bounded. It also
keeps these newly proven pure nonnegative operations in the ordinary integer
register scheduler. **Existing source code benefits automatically at -O2 and
-O3.** There is no new language feature, packed opcode, library, provider,
or assumption about the workload.

## Proof

For a nonnegative dividend $a$ in a proven interval $[0,B]$, positive integer
divisor $d$, and chosen power-of-two scale $S=2^s$, pick $m=\lceil S/d\rceil$.
If $a=qd+r$ with $0\le r<d$, then

```
a*m = q*S + q*(m*d-S) + r*m
```

The last two terms are nonnegative. The compiler computes their largest
possible sum across the last complete quotient bucket and the final partial
bucket. A plan is accepted only when that maximum is strictly less than $S$,
$m$ fits a positive signed 32-bit immediate, and the full low multiplication
fits unsigned 64 bits. Therefore a logical right shift of the low product is
**exactly** the quotient, even when the low product crosses bit 63. Remainder
is the original dividend minus the exact quotient times the divisor.

A signed interval is handled using its maximum absolute magnitude, with the
stronger bound that the whole product fits signed 64 bits. For a nonzero
negative dividend, the non-power-of-two reciprocal has a strictly positive
fractional residue on the corresponding magnitude. An arithmetic right shift
of its negative product produces one less than the truncating quotient;
adding the original sign bit recovers truncation toward zero. If all possible
magnitudes are below the divisor, the quotient is zero and the remainder is
the original dividend, but the dividend is still evaluated once. All effects,
bounds checks and traps in that expression remain in their original order.

Integer induction facts are proved only for an initialized counter with one
direct unconditional constant-step update, a stable integer bound, a matching
comparison and a proof that the final update cannot wrap. The invariant
covers the initial, continuing and exit header values. The analysis narrows
the interval only on true simple comparison branches. Mutated bounds,
conditional/multiple counter updates, unknown or wrapping arithmetic and
unprovable intervals retain the previous lowering. A zero divisor or
signed -1 division is not rewritten by this pass; their original traps and
remainder behavior remain unchanged. Existing power-of-two and already
proven Mersenne-remainder shortcuts remain separate.

The newly proven short reciprocal uses a low immediate multiplication,
shift, and (for remainder) multiplication/subtraction; signed plans use the
sign correction. Nonnegative pure operations can be nested with ordinary
pure wrapping arithmetic in the existing scratch-register scheduler. The
scheduler spills safely at excess pressure; effectful expressions use the
ordinary sequenced path.

```sh
python3 cicada.py opt-report benchmarks/bounded-reciprocals/repeated-audit.cicada -O3
python3 cicada.py opt-report benchmarks/bounded-reciprocals/repeated-audit.cicada -O3 --no-bounded-reciprocals
```

`--no-bounded-reciprocals` disables only this pass and restores the pinned
parent executable for all three new benchmark sources. The flag is for the
direct backend; the optional C backend is unchanged. The pass has no output
effect at -O0, -O1 or -Os. Windows x64 cross-builds were tested for deterministic
code generation, not executed on Windows. No physical GPU speed is inferred.

## Independent workloads and verification

The unchanged repeated audit is the exact earlier competitor-comparison
source, 256 rounds of 1,024 readings with round-varying seed. It computes total,
threshold count, first maximum index, longest threshold run, and adjacent
absolute change. The deterministic fixed case returns
`51850 313 64 8 34513`; the repeated case returns
`13109208 80567 24603 2441 8812374`. An independent Python oracle calculates
each field, including ties and consecutive runs. This pass leaves the
Cicada source and token count entirely unchanged.

The unrelated raster benchmark converts a NASA Blue Marble fixture
(1024×574 grayscale pixels) into a one-bit ordered-dither mask. Its 37×29
periodic tile permutes all 1,073 distinct ranks by a coprime multiplier and
scales the rank into the eight-bit threshold domain. Every one of the
587,776 mask bytes is independently calculated in Python; both programs
produce the same mask and checksum 18,162,885. The four proven short
reciprocals concern the geometric tile coordinates, rank permutation and
threshold scale, not the earlier audit's algorithm.

The benchmark harness checks all five native build levels, identical
source/packed outputs and generated C, exact ablation byte identity, and
the optional C result before timing. The old and new compiler operate on
the exact same sources, giving two genuine unchanged-source controls.

## Measured performance (same source, same host)

Linux on Intel Xeon Platinum 8573C; 60 randomized interleaved rounds after
five warmup rounds on each pinned logical CPU. All processes include
startup, output and any file I/O; per-round ratios are compared within
the same capture. These are elapsed-time medians, not isolated kernel
timings. The [full receipt](../benchmarks/bounded-reciprocals/verification.json)
includes source hashes, executable hashes, flags, output hashes, every
timed sample and optimization counts.

| Workload / pinned CPU | Parent Cicada | New Cicada | Rust | LLMLang | Median paired speedup over parent |
|---|---:|---:|---:|---:|---:|
| Repeated audit / 5 | 1.718 ms | **1.552 ms** | 1.915 ms | 2.134 ms | 1.113× (49/60 faster) |
| Repeated audit / 8 | 1.885 ms | **1.667 ms** | 2.045 ms | 2.213 ms | 1.110× (44/60 faster) |
| Image dither / 5 | 4.309 ms | **3.573 ms** | — | — | 1.203× (57/60 faster) |
| Image dither / 8 | 4.466 ms | **3.751 ms** | — | — | 1.200× (49/60 faster) |

For the repeated audit, the new compiler has a median per-round speedup
of **1.196–1.221× over Rust** (46/60 and 50/60 faster) and
**1.297–1.300× over LLMLang** (47/60 and 50/60 faster). The earlier
comparison used a different host capture, so only these same-session
paired measurements are the basis of the speedup claims. LLMLang is its
official v2.0.3 LLVM 22.1.8 Linux release with -O3/x86-64-v3;
Rust is 1.100.1 compiled with -C opt-level=3 -C overflow-checks=off,
without -C target-cpu=native. Cicada is the ordinary checked direct
-O3 backend. Each executable computes the exact same integer result,
but the compilers' default CPU-feature targets differ. These results do
not establish Rust/LLMLang parity across unrelated programs.

The repeated audit's source is unchanged at 160/158 tokens
(o200k_base/cl100k_base), versus 240/238 for Rust and 351/351 for LLMLang.
The compiler proves two short reciprocals for the fixed audit, three in
the repeated audit, and four for the dither. Both Cicada audit executables
remain 8,640 bytes; the dither remains 9,384 bytes. All 720 timed processes
matched the exact oracle output, including all raster bytes on every
dither run.

```sh
python3 benchmarks/bounded-reciprocals/verify.py \
  --parent /path/to/pinned-parent \
  --photo /path/to/blue-marble.jpg \
  --rust /path/to/pinned-rust-repeated \
  --llmlang /path/to/pinned-llmlang-repeated \
  --output /tmp/reciprocal-verification.json --cpus 5 8 --runs 60
```

The verifier pins the original photo, parent frontend, previously
measured Rust executable and previously measured official LLMLang
executable by SHA-256. The competitor sources and their exact compiler
commands are preserved alongside the receipt. See the [historical
controls](../benchmarks/bounded-reciprocals/historical-controls.json):
46 unchanged native/packed pairs, 16 unchanged eight-worker images,
two byte-identical validated SPIR-V shaders, native bootstrap, and
checked typed-particles/owned-meter outputs across native build levels
and C all remain intact by default. No historical benchmark receipt
was rewritten. The new focused tests exercise exhaustive small
intervals, 2,400 randomized ranges, signed and unsigned boundary
products, once-only effects and original traps, deep register-scratch
pressure, unstable/mutating loop bounds, wrapping counters, old packed
format and all build levels.
