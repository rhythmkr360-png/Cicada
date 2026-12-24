# Checked buffer rows and ranges

The Linux x64 optimizing compiler at `-O3` can now validate a simple sequential buffer loop as a single range. This works for existing source and packed programs; it adds no raw pointers, slice syntax, or new opcodes.

- For an eligible byte or 64-bit loop, the compiler checks the live handle, validates the entire nonempty span, and proves the positive index progression cannot wrap or step past the buffer. If successful, the generated loop can use direct loads and stores for that span. Byte stores still check the value fits one byte.
- If the proof cannot be established at runtime, the original checked loop runs. A partially valid span may therefore finish its valid prefix before the same error. A zero-trip loop does not check the handle.
- Other eligible loops can remember the first successfully validated pointer and length for up to two invariant handles while keeping bounds checks on individual accesses. Calls that may allocate, free, resize or otherwise invalidate the facts conservatively disable this reuse.

The rectilinear terrain renderer uses an unchanged source loop with a pixel counter and a byte offset. The compiler now proves that row and the final checksum scan as sequential ranges. The language and packaged compiler bootstrap are unchanged.

```sh
python3 niral.py run examples/checked-rows.nr
python3 niral.py opt-report benchmarks/terrain/terrain.nr
python3 niral.py run examples/checked-rows.nr --no-hoist-buffer-ranges
python3 benchmarks/terrain/bench_terrain.py --compare-buffer-ranges --runs 18
```

`--no-hoist-buffer-ranges` keeps the preceding inlined-per-access behavior at `-O3`. It disables both range proofs and loop-local metadata reuse without disabling other compiler optimizations. The older `--no-inline-buffers` switches off both inlining and its loop optimizations. Other optimization levels and target support are unchanged.

## Measured terrain results

One pinned logical CPU (AMD EPYC 9V74), 18 interleaved rounds per capture across all six order permutations. The two Niral executables use the same compiler and source, differing only in `--no-hoist-buffer-ranges`. Color and depth agree exactly with optimized Rust before any samples are timed. Each sample times three camera views.

| View size | Seed | Niral per-access (ms) | Niral range (ms) | Rust (ms) | Less Niral time | Faster rounds | Raw data |
|---|---:|---:|---:|---:|---:|---:|---|
| 640×400 | 20261221 | 21.03 | 19.60 | 12.99 | 6.8% | 14/18 | [JSON](../benchmarks/terrain/results-buffer-ranges/640x400-s20261221.json) |
| 960×600 | 20261221 | 33.20 | 29.16 | 20.22 | 12.2% | 18/18 | [JSON](../benchmarks/terrain/results-buffer-ranges/960x600-s20261221.json) |
| 640×400 | 17 | 22.10 | 20.44 | 13.47 | 7.5% | 15/18 | [JSON](../benchmarks/terrain/results-buffer-ranges/640x400-s17.json) |

The Niral executable was 17,576 bytes in both modes for this workload. This optimization narrows the gap; it does not establish that Niral is faster than Rust.
