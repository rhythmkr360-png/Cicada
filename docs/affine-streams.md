# Checked pointer induction in Star Thought

The compiler now calculates a stream's address once at loop entry, advances it by a constant stride, and uses the CPU's fixed-displacement addressing for loads and stores. Programs still use the ordinary checked binary64 load/store operations. This is not a special mode for particles or image filters.

## What GCC actually does

We compiled the **unchanged** [diffusion](../benchmarks/direct-fp-memory/diffusion.cpp) and [particle](../benchmarks/direct-fp-memory/particle.cpp) programs with GCC 14.2, `-O3 -std=c++17 -march=x86-64 -fno-fast-math -ffp-contract=off`, requested its vectorization report, and read the main loops. Two different mechanisms show up:

* **Diffusion:** GCC does not vectorize the whole innermost loop. Its assembly uses scalar `movsd` and `addsd` with constant displacements off a pointer, advances two pointers by 16 bytes over two pixels, and carries neighboring values in XMM registers between iterations. Turning off tree vectorization barely changes this benchmark. Treating the gap as just “C++ uses SIMD” would miss it.
* **Particles:** GCC increments the source/destination pointers by 48/32 bytes per record. It also packs x/y arithmetic within the loop with two-lane `subpd`, `divpd`, `mulpd`, `addpd` and paired stores. The distance calculation still uses scalar `sqrtsd`. Disabling tree vectorization increases GCC's time here.
* **Star Thought before:** Each checked memory operation recomputed an integer byte offset, checked its descriptor and byte range, and formed an indexed address. Direct XMM loads/stores from the preceding release improved this but did not remove the repeated address work.
* **Star Thought now:** The fast loop uses instructions like `movsd (%r10), %xmm9`, `movsd 10240(%r10), %xmm10` and `movsd %xmm8, (%r11)` in diffusion, followed by `add $8, %r10` and `add $8, %r11`. There is no metadata lookup or bounds check at each of these sites. The particle loop advances its two pointers by 48 and 32. **This release implements pointer induction, not GCC's rolling neighbor reuse or particle SLP.** It does not call a C++ compiler to compile Cicada.

This is an independent implementation of a compiler technique; no GCC code was copied. Background: [GCC optimization options](https://gcc.gnu.org/onlinedocs/gcc/Optimize-Options.html) (induction variable optimizations, predictive commoning and SLP).

## Proof and limits

* Only a simple signed `i < limit` loop with one unconditional unit increment, an invariant simple limit, no nested loops, calls, branches, I/O or metadata changes, and at least four binary64 memory sites including two loads. Bound the analysis and total duplicated code. A fast body may have one or two constant-stride streams; a single stream can have several displacements. Analyze assignments in source order, including aliases of the index before or after the increment.
* Affine integer expressions are normalized **modulo 2⁶⁴**, not as unbounded signed arithmetic. The guard first tests whether the loop runs. A nontrapping probe then validates each handle, the actual wrapped first byte and the final complete 8-byte word, including all intermediate displacements. A 64 MiB maximum trip count, stride at most 4,096 and bounded displacement range ensure the endpoint calculation itself cannot wrap after the start check. Negative starts, unaligned fields and wrapped-but-in-bounds offsets can be valid.
* A failed proof jumps to the **original checked loop at the original iteration**, not to a speculative trap. No data, FP value, store, or I/O is evaluated by the guard. Aliased buffers are permitted because all actual data accesses and floating operations remain in original order; the fast path never speculates a disjointness assumption. The old behavior for zero trips, invalid or freed handles, bounds, synchronous FP exceptions, NaN payloads, rounding and sticky flags is retained.
* Linux native x64 `-O3` only; no fast-math and no new ISA requirement. Existing specialized stream/range emitters retain priority; GPU and actual parallel dispatch stay on their existing paths. `--no-affine-streams` disables the pass. The original fallback costs code space: RX segment **8,440→9,000 bytes** for diffusion and **9,752→10,488** for particles.

## Measured result

Whole-process medians in ms; lower is better. Four warmups, 40 randomized rounds per pinned CPU. Intel Xeon Platinum 8573C; eight traversals per process including file input, allocation and checksum. No timed output-file write.

| Workload | CPU | Previous Cicada | Cicada now | C++ / GCC | GCC with tree vectorization off |
|---|---:|---:|---:|---:|---:|
| Image diffusion | 5 | 13.016 | **6.650** | 5.967 | 5.944 |
| Image diffusion | 8 | 13.356 | **6.795** | 6.063 | 6.039 |
| Particle integration | 5 | 17.236 | **13.654** | 12.933 | 15.008 |
| Particle integration | 8 | 17.235 | **13.978** | 13.227 | 15.306 |

Cicada used **49% less elapsed time** on diffusion (79/80 paired wins) and **19–21% less** on particles (78/80). Optimized C++ still used less time in both: Cicada took 11–12% longer for diffusion and 5.6–5.7% longer for particles. The nonvectorized GCC column is a diagnostic, **not** the performance baseline.

Each of **752,692 binary64 outputs** and both complete checksums matched the independent Python oracle, on eight builds including ordinary optimized C++, previous, off, packed, unoptimized Cicada and C backend. Source and packed produce identical native executables; disabling this pass reproduces the parent binaries. The shiny room renderer, Sobel filter, chroma, exposure, and telemetry binaries are byte-identical to the prior release.

To reproduce in a checkout (Python, Pillow, GCC/G++, GNU objdump on Linux x64):

```sh
git worktree add --detach ../cicada-before-streams 46055c3f979af8af6720e7be94fd1b97d14de799
python3 benchmarks/affine-streams/verify.py --baseline ../cicada-before-streams \
  --output /tmp/affine-streams.json --cpu 5 --cpu 8 --rounds 40 \
  --dump-assembly /tmp/affine-stream-assembly
python3 -m unittest discover -s tests -p test_affine_streams.py -v
```

Choose CPU IDs allowed on the test machine; omit `--cpu` to verify without timing. [Full receipt, source and output hashes, raw timings](../benchmarks/affine-streams/verification.json).
