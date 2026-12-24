# Map an existing immutable input: x22

For four-byte packed input such as RGBA8, use [x23](compact-input-map.md) to avoid expansion.

Use `x22(kernelID, input, output, count, seed, workers)` to transform an existing buffer of signed little-endian 64-bit words. Unlike [x21](native-parallel-map.md), the worker receives a value that came from the input, not just an index and seed.

```nr
@4(iii)i=$1+$2
@0()i{
 $0:=x0(24);$1:=x0(24);
 x8($0,0,10);x8($0,8,20);x8($0,16,30);
 !x22(4,$0,$1,3,5,2);
 !x7($1,8);!x7($0,8);
 x4($1);x4($0);^0;
}
```

This prints **3, 25, 20** on separate lines: three results written, the middle result, then the unchanged middle input. Compile with `python3 niral.py build example.nr -O 3 -o example`. The resulting native executable does not need Python.

## Values, bounds and aliasing

- `kernelID` is a literal callable function ID with signature `(iii)i`. Its arguments are **index, input value, seed**, in that order. It returns the value to store at the same index in the output. Neither the input handle nor a writable address is supplied to the kernel. The compiler checks the original function and its transitive callees before optimization: the [same integer/boolean purity rules as x21](native-parallel-map.md#contract) exclude buffer operations, printing, nested jobs, floating-point operations, recursion and unsafe divisors.
- Count is an element count, not a byte count. Only the first `8*count` bytes in each buffer participate. Input bytes never change; the output tail, including a non-word-sized suffix, is untouched. Once the call returns, the caller can write, resize or free either handle normally.
- Arguments evaluate once, left to right. Before any worker is launched or output is written, validate count (0–8,388,608), workers (1–64), then the input handle and its full byte span. Reject equal input/output handles, then validate the destination handle and its full byte span using the existing checked map dispatcher. All checks apply even to an empty map. Thus `x22(k,h,h,0,s,1)` is rejected, while two distinct live empty buffers are valid.
- **In-place maps are not supported:** passing the same handle traps with status 70, not a partially modified image. Niral has whole-buffer handles, not overlapping slice handles; two different live allocations do not overlap. An ordinary numeric input element or seed that happens to equal a handle is still just a number.
- x22 shares the **same** [sleeping worker team, disjoint static ranges/dynamic tiles and completion barrier](native-worker-pool.md) as x21. Interleaving the two operations does not create a separate pool. A compiler-generated adapter loads the validated word for the index and calls the pure kernel. Its private input-base/seed context stays valid until the synchronous barrier; retained descriptors clear it before reuse. No per-cell pointer or unchecked buffer operation is exposed in Niral.
- Supported with the optimizing, Python-hosted compiler on normal Linux x86-64/glibc 2.34+. Source and packed builds and the index/edit-context tools understand x22. The bundled native v0.7 stage1 does not yet compile it. The C, Windows and freestanding backends reject it instead of silently serializing. This is a single independent word per output, not neighbor access, arbitrary objects, concurrent mutation, or a general multi-input map.

## Real image: a desaturation slider

The [Niral example](../benchmarks/parallel-input/image.nr) and [Rust equivalent](../benchmarks/parallel-input/image.rs) transform **587,776 pixels** of [NASA's Blue Marble North America image](https://science.nasa.gov/svs/blue-marble-2002/), at its original **1024×574** size. Each pixel's alpha is preserved. Each pass uses a different integer blend between the original channels and the weighted gray value. Both use the exact same input, arithmetic, output representation and seeds.

One word holds one zero-extended RGBA8 pixel in both languages: 4,702,208 bytes of input versus 2,351,104 bytes for ordinary RGBA8. **x22 is not a packed-image decoder.** The benchmark separately measures the cost of getting bytes into and out of this layout rather than attributing that work to the map.

**Milliseconds per steady map**, same machine, first run / repeat. Serial is a normal loop; 1 is the map on the calling thread. Two setup maps are excluded here and reported separately in the raw results.

| Participants | Niral, input already in i64 words | Rust, same input |
|---|---:|---:|
| Serial loop | 7.70 / 7.49 | 4.42 / 4.40 |
| 1 | 7.38 / 7.09 | 4.67 / 4.25 |
| 2 | 3.90 / 4.03 | 2.33 / 2.55 |
| 4 | 2.45 / 2.53 | 1.48 / 1.59 |
| 8 | **1.83 / 2.01** | **1.17 / 1.30** |

At eight participants, Niral's paired steady-state gain over its serial loop was **4.25× / 3.73×**. Rust was faster in absolute time. For prepacked input, Niral's **first** eight-participant map took **2.08 / 2.15 ms** and the **second** (including establishing the reusable team) **2.16 / 2.14 ms**.

**From ordinary RGBA8**, Niral took another **3.57 / 3.64 ms** to expand the input and **3.51 / 3.56 ms** to compact the final output. Rust took **1.41 / 1.46 ms** and **0.85 / 0.89 ms** respectively. For a real eight-pass batch including process launch, file reads, allocations, conversions, all maps, checksum and shutdown, the eight-worker median was **28.51 / 28.96 ms in Niral**, **18.63 / 18.39 ms in Rust**. These are native measurements from decoded data, not timings for JPEG codecs. Shared Pillow JPEG→RGBA decoding took **2.58 / 2.93 ms**; optional Python preparation of already-packed input took **1.60 / 1.64 ms**, outside both native timings.

### Checks and reproduction

The [driver](../benchmarks/parallel-input/bench_image.py) pins the 123,661-byte JPEG by SHA-256 `cd67492dc384a2516604b5b0e7432146424025832306b310336e123045900eba`. A separate byte-wise oracle compares every final output pixel, including alpha, for both languages, both input layouts, and all worker counts. A short extra fixture exercises transparent and saturated channel edges. Each timed execution verifies sampled intermediate values and a full final sum. Final compact output SHA-256: `f20dd84faa8c400591a308466c8fa8d66a323ff3d049ae48e631f7cdfe6a1e87`. The source image is not redistributed.

```sh
curl -fLsS 'https://assets.science.nasa.gov/content/dam/science/cds/svs/a030000/a030600/a030614/blue_marble_modis_north_america_print.jpg' -o /tmp/blue-marble.jpg
python3 benchmarks/parallel-input/bench_image.py /tmp/blue-marble.jpg --rounds 16 --output /tmp/input-map.json
python3 -m unittest discover -s tests -p test_parallel_input.py
```

Two runs of 16 interleaved rounds after two warmups per variant. The processes used affinity masks on the first 1/2/4/8 allowed guest-visible cores, not individual per-thread pinning. The harness used Niral -O3, rustc 1.100.1 at opt-level=3, codegen-units=1 and target-cpu=x86-64, and in-process monotonic phase markers. Rust borrowed immutable input and used disjoint mutable output tiles, matching the large-range scheduling policy. A C compiler is needed only for the measurement shim; Pillow only prepares the common source. The [first](../benchmarks/parallel-input/primary.json) and [second](../benchmarks/parallel-input/repeat.json) receipts retain every timed invocation.

[Compatibility checks](../benchmarks/parallel-input/verification.json): eight ordinary executables and five x21-only voxel builds (all optimization levels) were byte-identical to the prior compiler; 174 tests passed and the 79,227-byte stage1 rebuilt byte-for-byte. Tests cover both spans, freed buffers, signed extremes, alias rejection, zero length, output tails, source immutability, nested argument evaluation, changing kernels/handles, failing worker creation and interrupted waits. The comparison is for this pointwise workload, not a claim of general image or language-wide performance.

Design references: Rust [mutable slice iteration](https://doc.rust-lang.org/std/primitive.slice.html#method.iter_mut) gives each produced item one writable slot, and [Rayon's indexed parallel zip](https://docs.rs/rayon/latest/rayon/iter/trait.IndexedParallelIterator.html#method.zip_eq) pairs corresponding elements. x22 adopts the idea of a checked common index domain, not their type systems: independently sized buffers are allowed as long as both cover the full specified prefix.
