# Local vector returns without record allocation

Named internal helper functions can return `v2`, `v3`, or `v4` values.
Same-unit calls expand to ordinary scalar locals, without allocating a
heap record for the returned vector. The existing numeric/packed wire
format and record runtime remain unchanged: the retained helper definition
uses an ordinary explicit record boundary, and compiled local calls have
already been expanded into scalar operations. This is not a new cross-module,
foreign, Wasm or multi-register vector return ABI.

```text
@1:advance(p:v3,goal:v3,k:d)v3{
 delta:=goal-p;turn:=cross(p,goal);
 q:=p+(delta*k+turn*0.00017);
 ^q;
}
```

A caller can write `p=advance(p,goal,k);` directly. The prior record-based
implementation called the same equations, then used a checked record,
read its three fields, and released the record each time.

[Full syntax, effect order, read-only borrowing, structured returns and
proof limits](vector-values.md) describes the feature. Source-only function
dependency metadata records the expanded calls for retrieval and guarded
patches. Exported and explicit shader entry points retain scalar or explicit
record boundaries.

## Matched results

The benchmark has two different workloads. The reflective room renders the
same two metallic spheres and glossy room, with the same four reflection
bounces, shading and tone mapping. Its helper returns a `v4` and borrows
the named read-only scene array. All 64,000 RGB pixels match the original
record-based implementation and C++. The independent 60,000-step three-vector
calculation has the same equations and six exact outputs as the previous
record-based implementation and matched C++.

Thirty-two randomized, interleaved runs on each of two pinned CPUs, with
process startup included. The current record control uses the same integrated
compiler (including the separate [guarded buffer regions](fixed-buffer-regions.md)
optimization), so the vector-return comparison does not credit a change to
another compilation pass as a language-level benefit.

| Workload | CPU | Previous Cicada record | Current Cicada record | Local vector return | C++ |
|---|---:|---:|---:|---:|---:|
| Reflective room | 5 | 27.336 ms | 26.724 ms | 24.993 ms | 22.440 ms |
| Reflective room | 8 | 26.929 ms | 26.827 ms | 24.925 ms | 22.453 ms |
| 60,000 vector steps | 5 | 3.215 ms | 3.231 ms | 2.163 ms | 2.234 ms |
| 60,000 vector steps | 8 | 3.165 ms | 3.169 ms | 2.161 ms | 2.106 ms |

The integrated result lowers elapsed time compared with the previous compiler
by 7.4–8.6% for the room and 31.7–32.7% for the independent vector calculation.
Against the same current compiler's record source, the local vector-return
form lowers time by 6.5–7.1% and 31.8–33.1% respectively. C++ still leads on
the room and effectively ties Cicada on this vector calculation. This does
not establish performance parity for arbitrary programs.

Complete authored source token counts for the independent workload:

| Tokenizer | Record Cicada | Local vector return Cicada | C++ |
|---|---:|---:|---:|
| o200k_base | 180 | 153 | 268 |
| cl100k_base | 179 | 153 | 268 |

The vector-return version uses about 15% fewer source tokens than the
record form. These are tokenizer counts, not measured model billing or
success rates. The room's explicit source is 2,010→2,002 o200k tokens,
with the smaller gain reflecting that only its return boundary changed.

## Reproduce

```sh
python3 benchmarks/vector-return-helpers/verify.py \
  --baseline ../pinned-parent --tokens --output report.json
python3 benchmarks/vector-return-helpers/verify.py \
  --baseline ../pinned-parent --tokens --cpus 5 8 --runs 32 --output report.json
python3 -m unittest discover -s tests -p test_vector_returns.py -v
```

The comparison requires a checkout of `07de1350cc5617516778fe378d64102d3b3c24de`
and a C++17 compiler. The optional tokenizer counts require `tiktoken`.
The binary64 C++ reference disables fast-math and fused multiply-add.
The harness verifies native O0/O3, generated C, and packed/source native
executable equality before timing. The full exact-pixel and timing
[verification receipt](../benchmarks/vector-return-helpers/verification.json)
contains raw samples and input/executable hashes.
