# Transform compact four-byte words: x23

Use `x23(kernelID, input, output, count, seed, workers)` when each item is already four bytes, for example RGBA8 pixels. Unlike [x22](parallel-input-map.md), this map does not require expanding items to eight bytes first.

```nr
@4(iii)i=$1+1
@0()i{
 $0:=x0(8);$1:=x0(8);
 x8($0,0,-1);
 !x23(4,$0,$1,2,0,2);!x7($1,0);!x7($0,0);
 x4($1);x4($0);^0;
}
```

This prints **2, 0, -1**. The two input cells contain `0xffffffff`. Each callback receives 4,294,967,295, adds one in i64, and writes four zero bytes. The original eight bytes remain unchanged.

## Exact contract

- Input is **little-endian unsigned u32**. The literal, compiler-checked `(iii)i` kernel receives `(index, zero_extended_value, signed_seed)`. Arithmetic inside the kernel still follows normal Niral i64 semantics. The four-byte output is the **low 32 bits** of the return value, exactly equivalent to modulo 2³². This is a deliberately *wrapping* store, not saturation or a range check: -1 writes `ff ff ff ff`, 2³² writes zero. Use x22 if all 64 bits matter. There is no native pointer or unchecked narrowing of an index or byte count.
- As in x22, evaluate arguments left to right. Before starting *any* worker: check count (0–16,777,216), participant count (1–64), input handle and its entire `4*count` prefix, reject equal handles, then check output handle and its entire prefix. Signed-invalid counts are rejected before multiplication. Both handles must be distinct and live **even if count is zero**. Short input/output, aliases and stale handles trap with status 70. A non-four-byte tail is fine: it is not accessed or changed. Success returns the element count.
- New x23-only extension: [bounded exact floating-point workers and counted loops](bounded-volume-kernels.md) are admitted when both integer conversions and every floating operation can be proved safe. x21/x22 remain integer-only.
- The same [transitive side-effect restrictions](native-parallel-map.md#contract), [sleeping CPU team](native-worker-pool.md), and synchronous completion barrier apply as in x21 and x22. A kernel cannot follow a handle, change other cells, launch a job or divide by an unverified divisor. Only the submitting thread publishes a new cell width, before creation/signalling; it cannot change width until every range finishes. Mixed-width programs select the store loop **once per range**, not once per cell. An x23-only program emits only the compact loop; programs without x23 retain their previous binary.
- Normal Linux x86-64/glibc 2.34+ with the Python-hosted compiler. The resulting executable uses native machine code and libc, not Python. The C, Windows and freestanding backends reject x23; the shipped native stage1 compiler does not support it. Ordinary builds use this pointwise CPU operation. A separate [experimental Vulkan kernel compiler/runner](vulkan-kernels.md) can extract a bounded x23 subset. Neither provides general references, convolutions or a JPEG codec.
- Design references: Rust’s [integer cast rules](https://doc.rust-lang.org/reference/expressions/operator-expr.html#numeric-cast) distinguish zero extension from deliberate low-bit truncation. [u32::from_le_bytes](https://doc.rust-lang.org/std/primitive.u32.html#method.from_le_bytes) defines byte order, while [non-overlapping mutable chunks](https://doc.rust-lang.org/std/primitive.slice.html#method.chunks_mut) illustrate the output ownership rule. Niral proves spans at dispatch, not through Rust's borrow checker.

## A real RGBA8 batch

We ran the [Niral](../benchmarks/compact-input/image.nr) and [Rust](../benchmarks/compact-input/image.rs) programs against NASA's [Blue Marble North America image](https://science.nasa.gov/svs/blue-marble-2002/). Same pinned JPEG as [the x22 benchmark](parallel-input-map.md#real-image-a-desaturation-slider), decoded once to **1024×574, 587,776 RGBA8 pixels (2,351,104 bytes)**. All four compared implementations take the **same compact file** and produce identical RGBA8. x22 and the word-layout Rust baseline expand it to i64 pixels then compact the final frame; x23 and native u32 Rust skip both conversions.

**Milliseconds per steady map**, first run / independent repeat, after the first two setup maps. Ordinary serial compact Niral currently reads/writes four separate checked bytes; the one-participant map is the apples-to-apples single-core baseline for scaling.

| Participants | Niral x22 (expanded) | Niral x23 (compact) | Rust i64 (expanded) | Rust u32 (compact) |
|---|---:|---:|---:|---:|
| Ordinary serial loop | 7.75 / 7.78 | 15.17 / 15.95 | 4.62 / 4.61 | 1.37 / 1.34 |
| 1, calling thread only | 7.47 / 8.13 | 7.58 / 7.88 | 5.03 / 5.14 | 1.05 / 1.11 |
| 2 | 4.03 / 4.31 | 4.05 / 5.61 | 2.47 / 2.74 | 0.94 / 0.90 |
| 4 | 2.63 / 2.81 | 2.93 / 3.00 | 1.59 / 1.76 | 0.57 / 0.56 |
| 8 | 2.08 / 2.32 | **2.14 / 2.27** | 1.38 / 1.46 | **0.49 / 0.55** |

**At 8 participants**, x23's same-round steady speedup over its one-participant map was **3.52× / 3.65×**. Relative to x22's steady kernel it was not a repeatable win (old/new paired ratio **0.95× / 1.06×**). The whole-batch improvement is real and comes chiefly from avoiding the extra representation: the old Niral input expansion took **3.99 / 4.25 ms** and final compaction **3.65 / 3.95 ms**. The direct path performs neither.

| Eight participants; milliseconds | Niral x22 | Niral x23 | Rust i64 | Rust u32 |
|---|---:|---:|---:|---:|
| First map, with scoped worker creation | 3.29 / 2.80 | 2.37 / 2.90 | 2.40 / 2.51 | 1.32 / 0.98 |
| Second map, including persistent team creation | 2.49 / 2.28 | 2.35 / 2.51 | 1.78 / 1.60 | 0.69 / 0.89 |
| **Whole process, eight transforms** | **32.72 / 33.87** | **23.59 / 25.67** | **22.35 / 23.69** | **12.07 / 12.27** |

The whole process includes program launch, file reads, allocations, conversions if required, all eight maps, final checksum and cleanup. Niral x23 used **26% / 25% less time** on a median paired basis than unchanged x22. Compact Rust remains considerably faster. This is a CPU comparison on one image and one kernel, not a language-wide ranking. The scalar Niral type is still signed i64: no promise of Rust's optimizer or a hardware/vectorized image pipeline.

### Reproduce and verify

```sh
curl -fLsS 'https://assets.science.nasa.gov/content/dam/science/cds/svs/a030000/a030600/a030614/blue_marble_modis_north_america_print.jpg' -o /tmp/blue-marble.jpg
python3 benchmarks/compact-input/bench_compact.py /tmp/blue-marble.jpg --rounds 16 --output /tmp/compact.json
python3 benchmarks/compact-input/bench_compact.py /tmp/blue-marble.jpg --rounds 16 --order-seed 54719 --output /tmp/repeat.json
python3 -m unittest discover -s tests -p test_compact_map.py
```

The harness verifies the downloaded JPEG SHA-256, then [an independent byte-wise oracle](../benchmarks/parallel-input/bench_image.py) checks **every final pixel**, including alpha, for all 20 combinations (four programs × ordinary serial/1/2/4/8) and a seven-pixel boundary/transparency fixture. Expected compact output SHA-256: `f20dd84faa8c400591a308466c8fa8d66a323ff3d049ae48e631f7cdfe6a1e87`. Every measured invocation checks intermediate samples and the full final sum. Use Pillow for common input, a C compiler for the seven-point monotonic timing shim, and Rust for the external reference. JPEG decode is outside *all* native timings; file emission for byte validation is outside the timed runs. Rust and Niral have the same tile geometry and core masks.

[First receipt](../benchmarks/compact-input/primary.json), [repeat](../benchmarks/compact-input/repeat.json) and [compatibility/QA](../benchmarks/compact-input/verification.json). Each run used two warmups and 16 randomized interleaved rounds per variant. The x22 comparison was run as a byte-for-byte match to its previous published executable. All **179 tests passed**, 23 old executables (ordinary, x21, x22, and mixed x21+x22) matched the previous compiler byte-for-byte, and the 79,227-byte stage1 reproduced exactly.
