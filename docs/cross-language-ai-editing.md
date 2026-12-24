# Cross-language AI editing input comparison

**Result:** in these three independently checked library workloads, Niral does **not** use fewer model-text tokens than idiomatic Python, JavaScript, Go or Rust. It uses fewer than C, and slightly fewer than C++ on the baseline fixture set. This is a local tokenizer benchmark, not a measure of actual model success, latency, billed usage, or production-wide language efficiency.

## Measured tokens

Three fixture packets, summed (one of each task), with `tiktoken 0.12.0`, **o200k_base**:

| Language | Raw library source and required metadata | Whole input packet | Matched focused packet | Focused + discovery catalog |
|---|---:|---:|---:|---:|
| Python | 426 | 1,134 | 1,048 | 1,162 |
| JavaScript | 579 | 1,303 | 1,212 | 1,332 |
| Go | 671 | 1,387 | 1,263 | 1,376 |
| Rust | 688 | 1,398 | 1,274 | 1,395 |
| **Niral** | **901** | **1,617** | **1,475** | **1,606** |
| C++ | 907 | 1,667 | 1,521 | 1,634 |
| C | 1,189 | 1,987 | 1,771 | 1,884 |

Niral's whole packets are 15.7% larger than Rust's, 42.6% larger than Python's, 3.0% smaller than C++'s, and 18.6% smaller than C's. Matched focused context reduces Niral's whole input by 8.8%, but the same technique also works in the other languages. Adding a short Niral syntax card to each whole packet (helpful for a model not trained on Niral) raises its total to **1,884**. That is a separately reported sensitivity, not silently assumed to be unnecessary.

The alternative `cl100k_base` encoding gives the same ordering for raw and whole context:

| Language | Raw source | Whole packet | Focused packet |
|---|---:|---:|---:|
| Python | 425 | 1,101 | 1,018 |
| JavaScript | 580 | 1,287 | 1,196 |
| Go | 671 | 1,374 | 1,250 |
| Rust | 685 | 1,384 | 1,260 |
| Niral | 897 | 1,600 | 1,459 |
| C++ | 900 | 1,646 | 1,500 |
| C | 1,184 | 1,969 | 1,753 |

The [full JSON receipt](../benchmarks/cross-language-ai/verification.json) records each workload, both encodings, source file hashes, exact serialized packet digests, toolchain versions, and independent oracle results.

## Workloads and fair comparison

- **Sorted search.** Finite integer and floating-point arrays, insertion positions, duplicate counts, first exact match, and membership. An independent linear oracle compares 180 queries × 5 outputs. Python uses the standard `bisect` module, Rust uses slice partitioning, Go uses `sort.Search`, and C++ uses standard search algorithms. C, JavaScript and Niral use explicit binary search. Niral's single-type-parameter bound is specialized for integers and doubles; callers currently need separate concrete definitions. All implementations have the same five operations/observable results, with real standard library reuse permitted.
- **Sensor smoothing.** Clip signed readings to [0, cap], causal integer rolling mean with short prefix windows, smoothed total and positive sample count. Forty deterministic edge/seeded cases include empty arrays, cap=0, duplicates and widths larger than the array. An independent direct-window oracle checks 784 output scalars. Source implementations use a running sum; allocations/returns/releases follow each language's usual idiom. Tests restrict integer ranges so Python/JS/Rust/Niral integer behavior is aligned and no wrapping differences or unsafe C overflow can confound the result.
- **Shared project normalizer.** Report and calibration consumers share a nonnegative normalizer, cleaned mean, and consecutive-rise logic. Independent source files preserve consumer/normalizer boundaries: Python/JS/Rust import modules; C/C++ use headers; Go shares a package across several files; Niral links local IDs through explicit project manifests. Sixteen cases check 64 scalar results, and a separate authored edit caps the shared helper at 10 and verifies another 64 results **without changing other source regions**. This is an equivalent behavior check, not proof that module/package visibility and compiler features in all languages are identical.

Each of the seven languages passed the above tests using its actual local toolchain: 900 + 784 + 64 baseline outputs and 64 post-edit outputs, or 1,812 scalar comparisons each (12,684 total). A separate Niral variant uses shared `.nmod` descriptors rather than repeated inline project manifests. Both its baseline and shared-clamp edit pass. In the project fixture its raw source drops from 364 to 348 tokens, but full packet grows from 682 to 720 because more source-file envelopes are needed. Both forms are reported rather than choosing the favorable one.

### What exactly is counted?

Source snippets are [stored by semantic role](../benchmarks/cross-language-ai/programs.py) and materialized directly into compilable files. Raw source includes language-required imports, includes, module/package descriptors and normal committed formatting; no token-minified alternate version or artificial padding. Generated common-oracle drivers are not counted as program source in **any** language. No standard-library source is expanded into any packet. The three review/edit instructions and behavioral contracts are identical across languages. Whole and focused packets serialize a JSON object containing the same task/header and file/region text; role labels and file metadata are counted. A separate discovery catalog charges the idealized list of all region names/paths. The focus selection is a fixed semantic graph: target plus necessary dependencies/direct consumers, excluding unrelated operations. It uses the **same curated target knowledge** for all languages. This benchmark does not establish target discovery recall or comparable IDE/workspace tooling.

The cold-project focused selection is an idealized matched extraction, not an observed model-driven cold search; catalog overhead is shown separately. Actual multi-turn fallback/retry cost can differ; see the [paired edit-efficiency benchmark](ai-edit-efficiency.md) for scripted replay estimates and importing a real usage ledger. A public tokenizer vocabulary's tokenization is not Claude's tokenizer; the counts do not establish model familiarity, edit correctness, or expected tokens per successful edit. Exact comparisons on these purpose-built examples do not justify a ranking for all software or models.

## Implications for Niral

1. **Broader standard libraries first.** One real Python bisect/Rust partition operation saves more text than punctuation-level compactness in a hand-authored binary search. Add reusable, documented generic searching, mapping, reductions, slicing and I/O primitives rather than individual workload-specific compiler tricks.
2. **Compositional generics.** Today's scalar template can specialize its own body, but a generic caller cannot select another template at its current type parameter. Ordinary typed cross-template calls would eliminate duplicated integer/double wrappers in this fixture.
3. **Measure readable source aliases.** Numeric slots and punctuation can tokenize as several tokens despite low byte size. Keep stable binary IDs while testing concise readable aliases, with local source maps; measure actual tokenizer text.
4. **Compact project context, not hidden topology.** Merge repeated import/descriptor context into one deterministic view without losing local ID meaning. Splitting metadata into more files may shrink storage yet increase prompt overhead.
5. **Adaptive retrieval.** Focused selection is not unique to Niral; prefer small sufficient context, but use whole files when the target is broad or lookup/discovery is more expensive. Keep comparing both arms.

## Reproduce

Requires the optimizing Niral reference compiler, Python 3, Node.js, recent Rust, C++17, C11 and Go (Go 1.21+ for built-in min/max). Set `NIRAL_GO` when the real Go executable is not on PATH; some systems have an unrelated program named `go`. The receipt identifies the tool versions used. Public tokenizer dependencies are optional for core compiler builds.

```sh
python3 -m pip install tiktoken==0.12.0
python3 benchmarks/cross-language-ai/compare.py \
  --output /tmp/cross-language-results.json
python3 benchmarks/cross-language-ai/compare.py --languages Niral Python Rust
NIRAL_TEST_TOKENIZER=1 python3 -m unittest discover -s tests -p test_cross_language_ai_benchmark.py
```

The first tokenizer lookup can download public vocabulary data. Tokenization and all comparisons run locally. Go is built with module downloads disabled and the local toolchain; this benchmark sends no source to any model provider and makes no paid or quota-limited inference calls. The core suite can run without the optional tokenizer and non-Niral toolchains; the full benchmark command requires every selected language to compile successfully. Any separately authorized model trial should keep exact task, constraints, oracle, selected context policy, model revision, and budget matched across languages and report all failed attempts.
