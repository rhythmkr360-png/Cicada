# Native integer affine sharing

Star Thought's Linux x64 `-O3` compiler removes repeated affine integer
arithmetic in hot regions. This is an internal typed-tree optimization:
Cicada source, packed AST, ABI, and checked buffer interfaces do not change.

For example, addresses of neighboring records might independently evaluate

```text
(day * stations + station) * 64
(day * stations + station) * 64 + 8
(day * stations + station) * 64 + 16
...
```

When the multiplier is a known integer and the row/column inputs cannot
change within the selected region, the compiler computes the common base
once and uses the individual displacements at their original use sites.
Source authors need not introduce an explicit address cache.

## Proof and limits

There are two related parts:

1. After small index-dependent loop specialization, propagate the proven
   integer/boolean literals into residual expression trees, including array
   index arguments. Do not interpret floating operations, memory reads,
   external calls, or inline blocks. Invalidate facts for all writes in the
   containing expression before substitution; only discard multiplication by
   zero when the other operand is a pure wrapping integer tree. Keep every
   iteration's real induction updates, effects, and control-flow order.
   Remove a now-unused internal literal declaration only if its local ID
   has no read and no other declaration/write within that iteration copy.
2. For ordinary loop-hot blocks, find pure signed-i64 affine expressions
   composed of variable/literal, addition, subtraction, negation, and
   multiplication by constants. The coefficient/constant algebra is
   performed modulo 2^64, matching the language's wrapping arithmetic.
   Extract a common coefficient vector only for at least three occurrences
   with distinct displacements and enough estimated saved arithmetic.
   Require all constituent slots to be unmodified and not declared in the
   region. A final unconditional constant induction increment can remain
   outside the shared prefix. There is no lifting through an inline or
   nested loop. The cached base is a fresh local defined before every
   replaced use. Calls, memory accesses, divisions, conversions, and
   floating expressions are never lifted.

The shared arithmetic is nontrapping. Every read and write still occurs at
the original point and retains the ordinary runtime/descriptor bounds
checks; invalid handles, overflowed offsets, short-circuit conditions,
first-trap behavior, and side-effect order are preserved. Rewriting an
offset does **not** establish a buffer-range proof.

The optimizer is deliberately bounded: up to four terms, signed 32-bit
coefficient/displacement immediates, bounded tree depth, at most 1,024
nodes per candidate region, ten shared bases and 32,768 region-node visits
per module. One base per region avoids an excessive increase in live
ranges. The prior small-loop specialization size limits still apply.
Windows, lower optimization levels, freestanding, raw parallel-kernel
and multi-worker record configurations keep the previous selection path.
The ablation switch `--no-integer-affine-sharing` disables both related
changes while keeping small-loop decision specialization enabled.

## Measured results

Pinned baseline: `3ccb5d330e79f7a5ddcfb5121d5e47a9d708c6df`.
Each disabled-pass executable matched that exact compiler's bytes.
Forty randomized interleaved launches after four warm-ups on each of two
pinned CPU affinities measured whole-process elapsed time, including
startup and I/O. C++17 used `-O3 -march=x86-64 -fno-fast-math -ffp-contract=off`.
Lower is better.

| Workload | CPU | Previous (ms) | Shared (ms) | C++ (ms) |
|---|---:|---:|---:|---:|
| Sobel, 640×360 | 5 | 5.270 | 3.876 | 3.517 |
| Sobel, 640×360 | 8 | 5.313 | 3.904 | 3.562 |
| 8-field telemetry audit | 5 | 20.102 | 19.272 | 9.964 |
| 8-field telemetry audit | 8 | 20.064 | 18.750 | 9.404 |
| Reflective room, control | 5 | 24.568 | 24.973 | 23.288 |
| Reflective room, control | 8 | 24.959 | 24.695 | 23.047 |

The Sobel workload uses the existing repository's rendered grayscale image;
all 228,404 interior magnitudes match the independent Python stencil and
C++. The telemetry workload uses a deterministic **synthetic** sensor log
with 131,072 packed eight-field records, audited eight times; all 131,072
scores match C++ and an independent integer oracle. The room control has
64,000 identical RGB pixels and shows no repeatable speed improvement.
There are no workload-specific branches in the compiler.

Sobel elapsed time was 26.5% lower on both affinities, telemetry 4.1–6.5%
lower; C++ remains faster on all three workloads. The executable RX segment
also shrank (Sobel 7,801→7,336 bytes, telemetry 8,087→8,031 bytes, room
21,128→21,096 bytes). This does not establish general compiler parity or
a GPU rendering advantage.

[Full timing samples, hashes, and correctness receipt](../benchmarks/affine-bases/verification.json)
include direct native source/packed equality, exact output SHA-256 and
matching unoptimized/native and C backend checksums.

Reproduce on Linux x64 with Python, Pillow, and g++ using two available
CPU indices (adjust to host affinity):

```bash
python3 benchmarks/affine-bases/verify.py --baseline /path/to/pinned/checkout \
  --cpu 5 --cpu 8 --runs 40 --output /tmp/affine-verification.json
```
