# Checked-buffer inlining on Linux x64

The native `-O3` compiler now emits checked buffer access directly for length, byte loads/stores, i64 and f64 loads/stores, and the argument count. It does not remove handle validation, bounds or byte-value checks, change how arguments are evaluated, or change the existing Niral syntax or packed format. Allocation, resizing, copying and file I/O still use runtime calls. The bootstrap compiler and its shipped bytes are unchanged.

For debugging or a smaller executable, use `--no-inline-buffers` on native `build`, `run`, `test` or `opt-report` while keeping other `-O3` optimizations. `-O0` through `-O2` and `-Os` already use buffer helper calls. This does not add memory-runtime support to other targets or backends.

```sh
python3 niral.py opt-report examples/memory.nr --lib stdlib/buffers.nr
python3 niral.py opt-report examples/memory.nr --lib stdlib/buffers.nr --no-inline-buffers
python3 benchmarks/terrain/bench_terrain.py --compare-buffer-inlining --runs 18
```

## Terrain results

One pinned logical CPU on an AMD EPYC 9V74 per test; 18 measured rounds across all six order permutations. Both Niral builds used the same compiler and `-O3`; the only difference was inlining. Optimized Rust is included as a reference. All color and depth samples matched before any timing. Figures are elapsed medians in milliseconds for all three views together.

| View size | Terrain seed | Niral calls | Niral inline | Rust | Less Niral time | Inline faster | Raw data |
|---|---:|---:|---:|---:|---:|---:|---|
| 640×400 | 20261221 | 18.22 | 14.11 | 8.68 | 22.6% | 18/18 | [JSON](../benchmarks/terrain/results-inline-buffers/inline-640x400.json) |
| 960×600 | 20261221 | 28.95 | 22.35 | 15.38 | 22.8% | 18/18 | [JSON](../benchmarks/terrain/results-inline-buffers/inline-960x600.json) |
| 640×400 | 17 | 21.45 | 15.09 | 10.04 | 29.6% | 17/18 | [JSON](../benchmarks/terrain/results-inline-buffers/repeat-640x400.json) |
| 960×600 | 17 | 29.77 | 22.64 | 15.22 | 23.9% | 18/18 | [JSON](../benchmarks/terrain/results-inline-buffers/repeat-960x600.json) |

The terrain executable grew from 13,480 to 17,576 bytes. These measurements do not establish a speedup for all programs. Rust was still faster in this workload.
