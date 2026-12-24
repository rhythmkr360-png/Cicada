# Reproduce benchmarks from the public checkout

This repository includes historical sample measurements, independent workload oracles and compiler comparison programs. A historical receipt can refer to an older local compiler snapshot not present in the public repository. It preserves the measured source/binary hashes, flags, results and timings; it is not a promise that the old checkout or binary is downloadable. Do not interpret old timings on a different host as a current head-to-head comparison.

## Current native integer audit: no historical checkout needed

From the repository root, on Linux x86-64:

```sh
python3 benchmarks/bounded-reciprocals/reproduce.py --verify-only
python3 benchmarks/bounded-reciprocals/reproduce.py --runs 60 --rust --tokens
```

The first command builds the fixed and repeated audit using the current compiler at -O3 with and without the bounded reciprocal pass; it also builds the packed AST and validates exact independent-oracle output and source/packed executable identity. This needs only Python, not a competitor compiler or network connection.

The timed command also compiles the included Rust comparison with locally installed `rustc`, and uses optional tiktoken to count raw source tokens. It chooses the lowest currently allowed logical CPU; pass `--cpus 2 3` (or other allowed CPUs) to repeat runs on more cores. Samples include startup and output, use randomized interleaving, and validate each output. The `parent` label in the new receipt means the **current compiler with the specific pass disabled**, not a separate earlier source revision. The historical receipt demonstrates byte-identical ablation for its original baseline; the new receipt reports whether the retained audit hash still matches it. Timings are hardware and compiler-version dependent.

For LLMLang, separately install the upstream official compiler and use
`--llmlang-compiler /path/to/llm-clang`; if its toolchain requires `LLM_CC=clang`, set that in your environment. This compiles the same included comparator solution, not an arbitrary vendor benchmark. The harness keeps the executable hash and reported compiler version and rejects differing outputs. Compiler and toolchain defaults may differ.

To run the independent dither workload, obtain the exact Blue Marble source JPEG documented in the [real-world benchmark](../benchmarks/real-world/README.md), install Pillow, and pass `--photo /path/to/blue-marble.jpg`. The fixture hash must match; every pixel of each output is checked. The harness will not silently substitute a different image. Source token counts are optional and require tiktoken's public vocabulary. The compiler itself uses no AI API.

The result is written to `public-benchmark-results.json` (or `--output FILE`). For original reported timings and full exact receipt, see [bounded reciprocals](bounded-reciprocals.md). Its older `verify.py` remains available for someone who has the original private baseline and pinned comparator executables; new users should use `reproduce.py`.

## Other runnable benchmark families

- `python3 benchmark-suite.py --runs 7`: scalar and paired-loop microbenchmarks with exact matched outputs and optional available C/Rust compilers.
- `python3 benchmarks/3d/bench_scene.py --help`: deterministic ray-tracing source, cross-language reference and output verification.
- [Real-world inputs](../benchmarks/real-world/README.md): USGS CSV, NASA image and Khronos geometry. Follow that guide to download the specific assets separately; historical hashes and counts are retained.
- [CPU neural inference](independent-dot-rows.md), [training step](checked-array-streams.md) and [volume ray marcher](bounded-volume-kernels.md): the linked benchmark directories provide source, workload definitions and archived measurements.
- [Vulkan kernels](vulkan-kernels.md): requires separately installed Vulkan/SPIR-V tools; software execution results are not physical GPU FPS.
- [AI context and token measurement](cross-language-ai-editing.md): local public tokenizer counts plus verified source/context construction, not actual LLM inference or billing.

## Verify correctness before measuring

```sh
python3 -m unittest discover -s tests
python3 examples/browser-animation/build.py
python3 bootstrap/verify_stage1.py
```

Regression tests are not performance tests. Keep test, build or other CPU-heavy processes out of a timing capture, and compare only exact matching outputs from the same host. Report compiler/tool versions and whether elapsed time includes I/O/startup. See [CONTRIBUTING](../CONTRIBUTING.md) for optional tools and [third-party provenance](../THIRD_PARTY.md) for fixtures and external dependencies.
