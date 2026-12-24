# Measuring Niral's editing context

Use local [tiktoken](https://github.com/openai/tiktoken) encodings to count the actual text sent in each simulated editing context. No model or external inference API runs, no private source is uploaded, and there is no API billing. A tokenizer vocabulary may download on the first run; the text is encoded locally.

```sh
python3 -m pip install tiktoken==0.12.0
python3 benchmarks/context/measure.py --output benchmarks/context/token-results.json
```

## Targeted inspection

Six fixed tasks cover a small demo, two ray tracer reviews, two focused terrain reviews, and one whole-terrain pipeline review. Each policy gets the same short Niral syntax card and task prompt. The baseline is the **entire canonical file**, formatted like `inspect --tiny`, with no original comments or layout overhead. The driver also records the raw whole-file baseline. The narrow lookup policies use `inspect --deps` and check that the exact selected code parses with its function dependencies. Sidecar text appears only where explicitly requested.

- **Known ID** loads code and its complete callee closure.
- **Known name** includes symbol notes on that same code, not a lookup index.
- **Cold full index** counts the symbol index and named code/closure together, when the target is not yet known.
- **Cold search** counts the query, up to three results from the symbol sidecar, and the named code/closure. If the set misses the target, the benchmark also charges a full-index fallback. All six hand-written queries included their intended target under this curated fixture; no model made the selection.

With `o200k_base` (full per-case counts for both encodings in [token-results.json](../benchmarks/context/token-results.json)):

| Task | Entire canonical file | Known ID | Known name | Cold full index | Cold search |
|---|---:|---:|---:|---:|---:|
| Demo addition | 338 | 96 | 135 | 239 | 155 |
| Ray-sphere hit | 2,235 | 350 | 419 | 640 | 503 |
| Ray reflection | 2,233 | 1,858 | 2,041 | 2,262 | 2,098 |
| Terrain edge | 1,688 | 114 | 142 | 307 | 189 |
| Triangle rasterizer | 1,689 | 941 | 1,078 | 1,243 | 1,158 |
| Whole terrain pipeline | 1,689 | 1,689 | 1,903 | 2,068 | 1,976 |

Median reduction versus the canonical baseline: **58%** with a known ID, **48%** with a known name, **28%** after a cold full-index lookup, and **43%** after cold filtered search. Filtered search helps in five of the six cases, but plain whole-file input is smaller if you need the entire terrain pipeline. `cl100k_base` showed about **42%** median cold-search reduction.

These are **input-context sizes**, not Claude token counts, billing totals, model accuracy, or tokens per correct edit. A real edit may need callers, tests, runtime contracts, repeated retrieval, output, or retries. `--deps` follows callees, not callers. The notes and search queries were authored for these examples; don't extrapolate search recall to unrelated projects.

## Whole Niral vs. whole Rust source

A separate, descriptive count of the source artifacts from three working reference comparisons, using `o200k_base`. Both sources are counted with their committed formatting. The default ray example includes the generated Niral CLI wrapper rather than comparing the engine alone to a standalone Rust binary source. Rust contains both square-root variants behind conditional compilation. Input validation and implementation structure can differ.

| Workload | Niral tokens | Rust tokens |
|---|---:|---:|
| Integer recurrence | 60 | 80 |
| Terrain renderer | 1,791 | 1,987 |
| Ray tracer and CLI | 2,731 | 2,452 |

Niral is smaller on two artifacts and larger on one. Neither shorter syntax nor smaller packed bytes guarantees fewer model tokens. The clearest measured advantage is retrieving less relevant code, not the language winning every full-file comparison.

For a workflow that also retains callers and affected in-source tests, see the [four checked edit cases](edit-context.md).
