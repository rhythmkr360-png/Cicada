# Guarded fixed-offset buffer regions

Adjacent direct integer reads already have a shared checked lookup, and
eligible loops already reuse checked descriptors. This candidate extends
the native Linux x86-64 range proof to **short straight-line or branched
regions** containing mixed integer, byte, and binary64 accesses. It does
not require an allocation at the same site: a buffer can be a parameter,
an existing local, or a returned aggregate.

A region starts at an actual access-bearing statement. The compiler
selects one unchanged handle local and finds scalar accesses with
nonnegative literal byte offsets and known widths. All instructions in the
bounded region must be understood. It rejects residual calls, printing,
other I/O, allocation, free, resize, loops, unknown metadata effects,
and any reassignment of the selected local. Inlined bodies are inspected
in full. It requires at least three accesses on every normal completing
path by a conservative branch and short-circuit count.

The largest end offset of the selected accesses defines an exact span.
The compiler makes a **non-trapping metadata probe** at the region
entrance:

- If the handle is live and the full span fits, the fast version uses the
  checked data pointer in a private frame slot for those fixed accesses.
  Every value is still read or written at its original source position.
  The fast version never caches data values, so writes through an alias
  remain visible. Byte writes retain their value-range checks, including
  evaluation of nested expressions before the actual store. Ordinary
  dynamic-offset accesses are still checked individually.
- If the handle is invalid or the whole region would not fit, execution
  uses the original checked statements. An optional branch can be
  skipped, or an earlier effect or different error can occur before a
  later invalid access. The probe itself never diagnoses an invalid
  handle, never accesses buffer data, and never changes first-trap order.

A short buffer may therefore take either a successful or a trapping slow
path according to the original program. The fast path uses ordinary
MOV/MOVZX/MOVSD instructions, preserving every binary64 bit, including
NaNs, signed zero and subnormals. Allocation, release, observable
handle identity, alias semantics and source/packed formats are unchanged.

The implementation is bounded to 24 statements and 240 inspected nodes
per versioned region, with at most 4,096 duplicated nodes per module.
It leaves checked parallel-map modules, dedicated range/cursor paths
and already-cached handles unchanged. It does not enter allocation-bearing
parallel record kernels (the existing worker proof forbids those in the
first place). It is disabled using either `--no-inline-buffers` or
`--no-hoist-buffer-ranges`.

Report counters `fixed_buffer_regions`, `fixed_buffer_region_accesses`
and `fixed_buffer_region_nodes` describe emitted static paths, not
dynamic hardware counters.

## Verification and measured trade-off

```sh
python3 -m unittest discover -s tests -p test_fixed_buffer_regions.py -v
python3 benchmarks/fixed-buffer-regions/verify.py \
  --baseline ../pinned-parent --output /tmp/fixed-regions.json
```

Use exact baseline `07de1350cc5617516778fe378d64102d3b3c24de`.
The focused tests cover optional out-of-range branches and short circuits,
nested store value traps, invalid-handle and byte-value precedence, alias
writes, free/resize/reassignment and residual-call barriers, unaligned
mixed f64 bitwise transfers, checked owned records, packed source parity,
and parallel-map/fallback controls. The ordinary native O0/O2/O3 paths,
disabled checks-sharing optimizations and C reference agree in the
supported cases. Existing direct shared-read regression tests also pass.

To reproduce the isolated candidate measurements, choose available CPU
IDs and run on an otherwise quiet host:

```sh
python3 benchmarks/fixed-buffer-regions/verify.py \
  --baseline ../pinned-parent --cpus 5 8 --rounds 32 \
  --output /tmp/fixed-regions.json
```

The [isolated repeat receipt](../benchmarks/fixed-buffer-regions/verification.json)
contains 32 randomized interleaved rounds per implementation on each CPU.
The entire reflective room image (64,000 pixels, checksum 814910394356)
and separate 60,000-sensor-record workload were byte-exact against the
previous compiler and strict C++ references; sensor totals additionally
match the Python oracle.

| Workload | CPU | Previous | Fixed-region | C++ | Paired previous/new |
|---|---:|---:|---:|---:|---:|
| Reflective room | 5 | 27.557 ms | 27.115 ms | 22.558 ms | 1.009x |
| Reflective room | 8 | 27.199 ms | 26.806 ms | 22.367 ms | 1.014x |
| Sensor records | 5 | 3.402 ms | 3.265 ms | 2.553 ms | 1.018x |
| Sensor records | 8 | 3.170 ms | 3.093 ms | 2.392 ms | 1.034x |

A preceding two-way run gave 1.007–1.016x paired room speed and
1.068–1.072x paired sensor speed. The repeat still favors the guarded
regions but by a smaller margin. Timing is full process elapsed time,
not an arithmetic-only kernel benchmark. The C++ record implementation
uses real per-sample allocation and release but not the Cicada checked
handle table.

This versioning adds a checked slow path. The executable ELF RX segment
increased from 17,336 to 18,520 bytes in the room (+6.8%) and from 6,616
to 6,840 bytes in the record workload (+3.4%). The complete disk images
remained unchanged in size (21,080 and 8,792 bytes respectively), within
existing page alignment. These are modest isolated workload improvements,
not a general speedup claim. Combining this pass with other changes
requires a new measured comparison.

The integrated compiler with the local-vector-return feature reproduced every
measured parent/candidate/C++ executable hash and output for these original
record-based workloads. The separate vector-return benchmark uses the updated
compiler for both its ordinary record and allocation-free helper variants.
