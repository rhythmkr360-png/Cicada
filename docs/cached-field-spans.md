# One checked span for nearby record fields

Reading eight fields of one record used to produce eight bounds checks, even
when Star Thought had already proved that the buffer couldn't be freed or
resized during the loop. The Linux x86-64 optimizer can now check that record
once, then load its fields directly. No new syntax or unchecked access is
exposed to programs.

## When it applies

At hosted serial native `-O3`, three to sixteen consecutive scalar local
assignments must read the same stable buffer at offsets from one unchanged
integer local, or at literal offsets. The union of the byte ranges must be at
most 128 bytes wide and include at least two distinct starting offsets. Fields
can be unaligned, sparse, overlapping, out of address order, or a mix of
bytes, signed 64-bit integers and binary64 values.

The existing loop descriptor proof excludes memory lifetime changes (including
through aliases or callees). A write, print, branch, call, trapping expression,
destination that changes the handle or base, or a change of handle/base ends
the group. No loads move across these boundaries. No change to the ABI,
source, packed encoding, language semantics, Windows, Wasm, C, parallel
kernels or GPU code. To compare against the previous emitter:

```sh
python3 cicada.py build program.cicada -O3 --no-cached-field-spans -o previous
python3 cicada.py opt-report program.cicada -O3
```

## Why failure still behaves the same

A lazy descriptor validates the handle at the first executed read, never
before the enclosing branch or loop runs. An eager descriptor uses its
existing cold branch to distinguish a stale handle from a valid but too-small
buffer. The index uses ordinary wrapping integer addition. The compiler first
checks that the span fits in the length, then compares its lowest start as an
**unsigned** offset against the last valid span start. The lowest start is
itself an accessed field. If it is valid, adding at most 127 cannot wrap (the
maximum buffer is 64 MiB). This also admits a negative base plus a positive
field displacement when their actual wrapped address is valid.

If a group fails, the only work skipped before its first failing member is an
unobservable assignment to a local from the same buffer. No trapping
arithmetic, stores, printing, or function calls can be inside the group, and
all out-of-bounds fields produce the same fatal diagnostic. The checks retain
the original stdout, stderr and exit status even when a different field is the
first invalid one in source order. On success the loads still execute in
source order. Binary64 fields are loaded as bits, without floating-point
arithmetic; signed zero and NaN payloads are preserved.

## Measured against the unchanged public parent

The [receipt](../benchmarks/cached-field-spans/verification.json) contains
every raw sample, compiler/input/output hashes, and exact commands in the
[verification harness](../benchmarks/cached-field-spans/verify.py). Medians
are milliseconds for **the entire process**, including startup, file reads,
allocations, eight passes and the checksum. Four warm-ups were discarded;
40 rounds shuffled current, parent and optimized C++ within each round on
each pinned CPU. No physical GPU was involved.

| Workload | CPU | Parent | Current | C++ `-O3` | Current faster than parent |
|---|---:|---:|---:|---:|---:|
| 131,072 eight-field telemetry records | 5 | 18.17 | 14.48 | 9.38 | 39/40 rounds |
| same | 8 | 20.13 | 16.17 | 10.75 | 39/40 |
| 230,400 RGB pixels, channel range (chroma) | 5 | 6.34 | 5.68 | 4.80 | 36/40 |
| same | 8 | 6.85 | 6.04 | 5.24 | 34/40 |

On this host the change cut elapsed time by about **20%** for the telemetry
audit and **10–12%** for the separate image pass. C++ was still faster on
both. The timing does not compare cost per AI edit or establish general
Cicada/C++ performance. The Sobel filter and reflective-room renderer emitted
byte-identical executables, so there is no claimed speedup for either.

Each of the seven builds (public parent, switch off/on, packed, native O0,
C backend and C++) produced the exact independent output **for every record
or pixel**, not just matching sums. Reproduce with Python 3.12+, Pillow, g++,
and a clean checkout of parent commit `a03636cd1fbb7e0418f1afffc8a45a1eac022921`:

```sh
python3 -m unittest discover -s tests -p test_cached_field_spans.py
python3 benchmarks/cached-field-spans/verify.py --baseline /path/to/parent \
  --cpu 5 --cpu 8 --runs 40 --output /tmp/field-spans.json
```

Substitute CPUs allowed on your machine (omit both CPU options for correctness
only). The independent image workload measures RGB channel range on the
existing 640×360 scene, not ray tracing or a new rendering benchmark.
