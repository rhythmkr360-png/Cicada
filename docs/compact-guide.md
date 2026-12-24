# Compact model guide

`ai-context --json --model-payload` now gives the editor a short syntax
guide in `model_text`. The host retains the full packet, including exact
target and snapshot digests. Send the model the task, the actual
`model_text`, the edit/output instruction, and any conversation history you
intend it to use. Sending every JSON field defeats the purpose. Nothing in
this option minifies the program, changes compilation, or renames a function.

```sh
python3 cicada.py ai-context report.cicada --ownership checked \
  --mode whole --target report --json --model-payload --metric o200k_base
# Ask again with the original syntax card, bound to the same validated input:
python3 cicada.py ai-context report.cicada --ownership checked \
  --mode whole --target report --json --model-payload --guide full \
  --expect-context "$SNAPSHOT"
```

Existing human-readable text and regular JSON default to the original card.
Use `--guide compact` or `--guide full` to choose explicitly for the model
field. `--no-card` still retains ownership and API obligations. Compact view
explains the forms found in the *retrieved source*, not the rest of the
project and not guesses about what the requested change might be. It lets
the source exemplify the spelling; gives shared range and array rules once;
and retains ownership, bounds, evaluation order, empty results and tie
behavior. For sorting binary64 or generic arrays it explicitly describes
NaNs and signed zeros. It also retains actual source, versioned API
contracts, scope, possible effects, and omitted-definition information.
An unrecognized declarative form or shortcut uses the full original model
card rather than silently skipping its guidance. A missing source body is
a separate problem: use `--include SYMBOL`, `--mode focused/whole` or
`--library source` on the same snapshot.

## Measurements

These are **complete input plus reference edit** in o200k_base for the same
task, program, target and outcome. The full guide is the control; both
conditions charge instructions, source, legend, context and reply. No model
was called. The command's human text and host-only selector are not sent
to the model in either condition.

| Known target (whole mode) | Full guide | Compact guide |
|---|---:|---:|
| Ledger, explicit loops | 413 | 398 |
| Ledger, find/filter/scan | 425 | 361 |
| Alerts, explicit loops | 423 | 412 |
| Alerts, find/filter/scan | 436 | 375 |
| Ranking, explicit sort and maps | 580 | 570 |
| Ranking, sort/reverse/zip | 386 | 379 |
| Catalog, explicit sort and duplicate removal | 695 | 665 |
| Catalog, unique/filter/reverse | 409 | 384 |
| Meter (705 source tokens; 2,176 checked values) | 1,150 | 1,089 |

On the ledger and alerts, the new forms went from *more expensive* than
explicit loops with the full guide to **37 tokens cheaper** on each task
with the compact guide. These are not gains in compiler speed or proof that
models make fewer mistakes. The 500-token meter target is not met.

Knowing a target matters. On the query-form ledger, a compact known-target
whole edit took 361 tokens; cold catalog selection and a separate compact
slice took 519. A cold catalog, an insufficient compact slice, and a second
request with the original full focused guide took 941. The receipt charges
all requests, scripted selection/fallback replies, and the actual final
edit; a retained-history case charges the catalog turn a second time.

See the [reproducible benchmark](../benchmarks/compact-guide/measure.py)
and [receipt](../benchmarks/compact-guide/verification.json) for 15 fixed
program/edits, both o200k_base and cl100k_base, detailed input/output counts
and independent result checks. Some new instructions improve safety more
than they shorten a prompt. There is no general token bound for an arbitrary
program, tokenizer or fallback history.
