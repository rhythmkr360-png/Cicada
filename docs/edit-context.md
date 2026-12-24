# Package context for a focused edit

`edit-context` reads the Niral call graph and builds a packet around one function or test. Use a numeric ID or a name from optional symbol notes. It does not modify source, contact a model, or change the compiler or packed format.

```sh
python3 niral.py edit-context examples/demo.nr fibonacci --symbols examples/demo-meaning.json --tiny
python3 niral.py edit-context examples/demo.nr fibonacci --symbols examples/demo-meaning.json --runnable --tiny > /tmp/fib-context.nr
python3 niral.py test /tmp/fib-context.nr
```

- **Compact**, the default, includes the target and all its callees, the exact expressions that call the target, and every in-source test whose call graph reaches it. Each test is listed once with one shortest witness path. A recursive function can appear as its own caller. A function used only by tests is not treated as unused.
- **Runnable** includes full direct caller bodies and every function those bodies and tests need. The result type-checks on its own; it does not invent an entry point or tests that the input did not contain. If the included entry point is absent, the package is not a standalone executable. It may be bigger than the complete source.
- JSON includes `unexpanded_calls` for references left out of compact mode. Caller snippets show argument expressions, not the surrounding branch conditions. Use runnable mode or open the original caller when changing what arguments mean, when errors occur, or what side effects are allowed.
- The graph only covers the input and explicitly supplied `--lib` files. External tests such as the renderer's Python pixel checks are **not** inferred. Keep running the project's external suite when it has one.

The packet records the target's structural digest. Apply an edit to the original file or a working copy with `niral patch FILE ID --expect DIGEST`. A stale digest stops the write. Patching has its own syntax and type checks; the graph itself is not a proof that an edit is correct.

For [named source](readable-source.md), numeric IDs and aliases are both accepted for inspection. JSON includes the original named declaration and `named.source_sha256`; patch with the entire declaration using that source digest, or use a [snapshot-bound fragment patch](fragment-patches.md) for one unique token-aligned body replacement. A generic family edit affects all siblings. Tiny/runnable context remains canonical numeric source rather than reconstructing the aliases or source text from packed data.

For multi-root project edits, named generic-family deduplication, adaptive whole/focused retrieval, reviewed pinned-library API contracts and a host-retained exact patch snapshot, use [ai-context](ai-context.md). This is an additional source/context view; existing canonical edit-context output remains unchanged.

## Measured editing packets

```sh
python3 -m pip install tiktoken==0.12.0
python3 benchmarks/context/measure_edits.py --output benchmarks/context/edit-results.json
```

The driver applies four **authored** patches to scratch copies, using the target digest and testing the results. The token counts use local `o200k_base`. Each version includes the same task text and patch instruction, and the canonical whole-file baseline includes the same target digest. Compact and runnable packages use the optional symbol metadata.

| Checked edit | Whole file | Compact plus callers/tests | Runnable |
|---|---:|---:|---:|
| Iterative Fibonacci | 370 | 319 | 393 |
| Repair a seeded addition bug with indirect tests | 410 | 308 | 437 |
| Reuse the ray–sphere dot-product sign | 2,227 | 712 | 1,919 |
| Rewrite terrain edge ownership | 1,677 | 169 | 970 |

Compact input was **46.45% smaller at the median** and smaller in all four cases. Runnable mode was smaller in only two cases and **3.81% smaller at the median**. Both graphics edits passed exact output comparisons; the ray comparison checked every pixel at 640×360 with both square-root modes, and terrain included a hand-checked depth/RGB fixture. Both demo edits passed **11/11** in-source tests; the seeded addition defect failed its four affected tests before the repair.

These checks demonstrate valid edits and smaller **input packets**, not successful edits by an AI. No model was run. They don't measure Claude usage, tokens spent on model retries, or generalized speed versus Rust. See [per-case counts and test results](../benchmarks/context/edit-results.json).
