# Proved fresh-buffer initialization

A short-lived flat record still uses the checked heap-buffer runtime. Its
constructor evaluates arguments left to right, allocates an ordinary distinct
handle, writes fields, and returns the handle. No source, packed wire, ownership,
reference aliasing, or allocator semantics are changed by this optimization.

At native Linux x86-64 `-O3`, the compiler recognizes a literal-size allocation
(`x0(N)`) followed immediately by two or more fixed-offset scalar stores into
that same newly assigned handle. The run is accepted only while:

- Each byte or eight-byte write fits completely within the allocated extent.
- Each byte value is a proved in-range literal.
- The value is a scalar literal/local read or a boolean-to-integer identity
  conversion. No call, allocation, arithmetic with possible exceptions, alias
  mutation, resize, or other external effect is crossed.

The runtime still performs the original size and handle-count checks, actual
`calloc`, allocation failure check, and handle-table registration. Its internal
return convention supplies the new handle in RAX and its table-entry address
in R11. The typed call restores saved floating-point locals without touching
this address. The compiler stores the handle as usual, then takes the new
data pointer from the entry and emits the proven initial stores in their
original order, using MOV/MOVSD. It performs no floating-point arithmetic or
conversion on stored binary64 data.

Only the successful fresh prefix needs no redundant revalidation. A store
with unknown offset, invalid extent/value, or effectful expression stops the
run and uses the normal checked emitter, preserving first-trap order and
all earlier effects. Subsequent reads, writes, releases and aliases behave
exactly as before. The 65,536-allocation lifetime limit, even for promptly
released allocations, is unchanged.

The implementation is disabled with `--no-inline-buffers`. The raw parallel
map module path is unchanged; allocation is excluded by existing worker
validation in all actual parallel kernels. A worker-count request that cannot
produce a parallel record dispatcher does not change serial code generation.
Specialized checked range kernels and cached descriptors do not enter this
fresh-store path.

The report counters are `fresh_buffer_store_groups` and
`fresh_buffer_stores` (static emitted groups and stores, not runtime counts).

## Verification

```sh
python3 -m unittest discover -s tests -p test_fresh_buffer_stores.py -v
python3 benchmarks/fresh-buffer-stores/verify.py \
  --baseline ../pinned-parent --output /tmp/fresh-stores.json
```

The baseline is commit `1e5388d78c995ab7725680e4c28b9d4310dfa7e3`.
The focused tests cover mixed and overlapping byte/word/f64 stores, unaligned
and large constant offsets, exact NaN payloads/signed zeros/infinities/
subnormals, typed-record construction and checked ownership, alias mutation,
first-trap ordering, rejected dynamic inputs, actual allocation failure under
a memory cap, the handle-count limit, parallel-map exclusion, and identical
fallback with an ineligible worker request. The ordinary source, packed AST,
native O0/O2/O3, disabled buffer inlining, and C reference paths are checked
where those modes are supported.

The independent exact-output harness compares the reflective room's complete
64,000-pixel image and a separate 60,000-sample mixed-field sensor record
workload against the pinned previous compiler and strict C++ references.
The record result is also checked against a Python oracle.

To measure elapsed time on a quiet machine, supply two available CPU IDs:

```sh
python3 benchmarks/fresh-buffer-stores/verify.py \
  --baseline ../pinned-parent --cpus 5 8 --rounds 32 --output /tmp/fresh-stores.json
```

All timed programs are checked for exact output on every invocation. The
measurement includes process creation, allocation/free, checked handle
runtime and output; it is not arithmetic-only throughput. The C++ sensor
reference also performs a real `calloc` and `free` each iteration (a
non-inlined factory), but has no Cicada monotonic checked handle table. Its
performance does not establish identical runtime safety.

The [recorded verification](../benchmarks/fresh-buffer-stores/verification.json)
used 32 randomized, interleaved rounds per workload on each of CPUs 5 and 8.
Every room RGB byte matched (64,000 pixels, checksum 814910394356); every
sensor total matched the two native compilers, C++ and the Python oracle
(51,428 valid samples).

| Workload | CPU | Previous | Fresh stores | C++ | Paired previous/new |
|---|---:|---:|---:|---:|---:|
| Reflective room | 5 | 27.464 ms | 26.943 ms | 22.218 ms | 1.020x |
| Reflective room | 8 | 27.551 ms | 27.036 ms | 22.172 ms | 1.016x |
| Sensor records | 5 | 3.612 ms | 3.207 ms | 2.450 ms | 1.107x |
| Sensor records | 8 | 3.408 ms | 3.153 ms | 2.342 ms | 1.099x |

In the separate preliminary two-way run, the room result was also modest
(1.010–1.020x paired), and the independent sensor record result was
1.063–1.078x. The three-way repeat confirms the benefit, particularly for
allocation-heavy records. Both workloads still favor C++ on elapsed time.
This is a bounded native code-generation improvement, not stack allocation,
allocation elimination, a change to source language semantics or a general
speed claim.
