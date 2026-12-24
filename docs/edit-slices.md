# Checked context slices for narrow edits

When fixing one named function, an AI often needs that function's full local implementation and the interfaces through which it is called, not every transitively affected caller's complete implementation.

```sh
# Known target:
python3 niral.py ai-context report.nproj --also calibrate.nproj \
  --ownership checked --mode slice --target math.nonnegative --json

# Unknown target: inspect editable named symbols first.
python3 niral.py ai-context report.nproj --also calibrate.nproj \
  --ownership checked --mode slice-catalog --json
```

The model-facing payload is `model_text` in JSON. The host retains the exact snapshot, targets, source digests, project paths, roots and ownership mode. Re-retrieve with the same `--expect-context` digest. Use the selected declaration's source digest and the snapshot in a [guarded fragment edit](fragment-patches.md).

## What the slice includes

- **Exactly one editable named declaration**, including all concrete specializations sharing a generic family body. All of its source is retained: parameters, types, local bindings, expressions, control flow, imports and any declaration-local trivia. The whole transitive dependency closure of the target and explicit `--include` roots remains visible, including recursive strongly connected groups. For exact reviewed locked libraries the existing interface contracts may terminate that walk instead of repeating their bodies. Unknown package implementations remain actual source. Request `--library source` to expand the target's called bodies.
- **Every statically affected caller and test.** Affected source test bodies are included exactly; their directly called dependencies outside the target/include closure get signatures or an exact recognized API contract. Other affected caller bodies may be omitted, but their IDs, signatures, edges toward the target and possible current effects are listed. Direct calls to the target include exact canonical use expressions, type-annotated numeric slots and a use role such as return, assignment, print, index, branch or loop condition. These are linked expressions, not authored named code and not runnable isolated snippets.
- **Current transitive effects.** The writer parameter lists reuse the same checked ownership fixed point for each linked project root. Separate logical module keys preserve distinct root IDs, even when both roots have `@0`. A listed writer parameter requires an exclusive borrow; other aggregate inputs are borrowed read-only in the checked analysis. The summaries also mark aggregate returns as owned and propagate possible print/argc operations. An empty list does not mean purity: allocation, traps, divergence and result dependency may still matter.
- **Explicit omissions and fallback.** The machine packet lists retained/summarized IDs, omitted caller count, exact provenance and omitted function count. If a future unsupported call-use form would hide a direct invocation, slice retrieval fails rather than silently discarding that use. Locked/nonnamed/packed input and manual ownership mode are not selectable slice targets. A simple editable-only catalog excludes such targets and does not disclose the correct target or the fragment to change.

This is a partial **editing view**, not a static proof that a behavioral change is safe. A use expression does not prove surrounding control flow. Transitive signatures do not convey each consumer's algorithm. A model must retrieve omitted caller bodies when its edit depends on them: use `--include module.@ID`, or `--mode focused` / `--mode whole`. For broader work, retain the existing focused or whole context and run the actual test suite. A shared edit still requires both original digests and validation of each included root; external callers/tests not supplied cannot be guaranteed.

```sh
python3 niral.py ai-context report.nproj --also calibrate.nproj \
  --ownership checked --mode slice --target math.nonnegative \
  --include levels.@1 --expect-context SNAPSHOT --json
```

Existing auto-selection is not changed. An agent that already knows its task is a narrow local edit may compare packet sizes locally: use slice when the narrower view is sufficient and cheaper; use ordinary focused/whole when it is not. No extra model call is needed to count local candidate packets.

## Verified token comparison

The [receipt](../benchmarks/edit-slices/verification.json) reproduces the same prior exact fragment proposals, contracts, datasets and language implementations. The Niral slice is created by the actual CLI and applied by the snapshot-bound patch command. The benchmark's mainstream comparison uses fixed source-role metadata, actual dependency sections and real caller header/use excerpts; this is a deliberately equal-scope reference adapter, not a production static analysis engine for those languages. It does not assume a free correct target guess or provide the old fragment as input.

Each warm row includes the complete task and contract, the proposed context, the output instruction and the exact authored, oracle-checked edit. Snapshot/target metadata is counted separately as a host selector in every language. The model was not run.

o200k_base, warm focused fragment task (three fixed workloads; totals include input plus output):

| Language | Prior focused | Slice adapter | Smaller applicable warm view |
|---|---:|---:|---:|
| Niral, complete semantic context | 1,723 | 1,620 | 1,594 |
| Python | 796 | 918 | 796 |
| JavaScript | 953 | 1,122 | 953 |
| Go | 1,001 | 1,066 | 982 |
| Rust | 1,035 | 1,104 | 1,010 |
| C++ | 1,251 | 1,294 | 1,218 |
| C | 1,471 | 1,464 | 1,421 |

The same Niral scripted output costs 78 tokens in each warm scenario. The slice reduces total cost by 6.0%; locally preferring the smaller, task-appropriate existing packet gives 7.5% reduction. Search's tiny caller is better with prior focused (474 vs 500); smoothing benefits (620 → 595), as does the shared project (629 → 525). If both previously supplied extra related functions must be included, the slice grows to 1,737 tokens, so retaining the old view is better. Host metadata adds 316 tokens separately, not silently charged as model input; comparable per-language metadata is recorded.

For the independent larger seven-function classifier, the identical 17-token Niral edit needs **566 → 385** complete input/output tokens (32.0% less). The equivalent Python slice is 225 and Rust slice 268, so Niral is not lowest even here.

### Unknown-target and fallback cost

The same three fixed tasks, with an explicit cold catalog, scripted target-selection output and complete follow-up slice:

| Niral route | Complete tokens |
|---|---:|
| Whole project, no target selected upfront (output selects target + patch) | 1,781 |
| Editable catalog then slice, separate requests | 2,275 |
| Editable catalog then slice, previous catalog/answer retained again in history | 2,930 |
| Ordinary full catalog then slice | 4,275 |
| Known-target slice, then an additional focused fallback request | 3,283 |
| Known-target slice, then an additional whole fallback request | 3,388 |

Cold discovery is not free. The editable catalog makes that route much cheaper than the older catalog, but **cold whole retrieval is cheaper for these small fixed tasks**. The classifier's catalog+slice path is 555 vs 561 for cold whole: essentially a tie. The separate-request fallback includes the first slice request and a retrieval-request reply; the complete next prompt is charged again. Cold-plus-fallback, retained-history catalog cost, both tokenizers and all equivalent mainstream cold/whole/fallback measurements are retained in the receipt.

### Correctness

All 21 fixed language/task combinations and the independent Niral, Python and Rust classifier reproduced their previous exact pre/post-edit oracle hashes: 900 search, 784 signal and 64 shared-project scalar outputs per version, plus 405 classifier outputs per version including five changed tied cases. Niral's source, packed input and native images match the previous edit receipt. A deliberately aliased second consumer rejects a new writer despite the first root being valid. The 477-test regression suite passes, including four new slice tests; 46 historical native/packed controls, 16 additional eight-worker images, two validated SPIR-V modules and the native stage-1 compiler are unchanged.

### Reproduce

```sh
python3 -m unittest discover -s tests -p test_slice_context.py
python3 benchmarks/edit-slices/measure.py --baseline PATH_TO_PINNED_PARENT --output /tmp/slices.json
```

Use the existing repository toolchains and tiktoken 0.12.0. The optional baseline argument verifies the historical native, packed, parallel, shader and stage-1 controls. This experiment measures source/context size and scripted successful output only, not live model correctness, usage or retries.
