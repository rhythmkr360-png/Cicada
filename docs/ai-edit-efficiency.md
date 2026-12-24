# AI edit efficiency: paired offline trials

The earlier [context benchmark](context-benchmark.md) and [four edit packets](edit-context.md) count focused source retrieval. This extension asks a harder question: what happens after charging discovery, fallback, test feedback and revised submissions? It uses the **same Niral language, task, syntax instructions, fixtures, allowed changes, tests and declared trial budget** in both comparison arms.

## Results, no inference calls

Exact serialized text counts with **tiktoken 0.12.0, o200k_base**, on the three fixed fixtures:

| Task | Whole canonical packet | Targeted packet | Whole first submission replay | Targeted first submission replay |
|---|---:|---:|---:|---:|
| Known @4 Fibonacci | 622 | 512 | 934 | 824 |
| Cold shared normalizer across two projects | 1,089 | 1,589 | 1,710 | 6,063 |
| Broad edit across five functions | 652 | 777 | 994 | 1,585 |

The focused Fibonacci packet is **17.7% smaller**; charging the scripted request and replay of its prefix reduces that advantage to 11.8% in simulated input. Targeted retrieval is worse for the other two fixtures (46% and 19% more packet tokens). In particular, the cold policy charges its initial query, both full-index fallbacks, and focused packets from both consumers, rather than quietly assuming a known target or perfect search. The broad control charges its index lookup before falling back to the full file. These results are a reason to make retrieval adaptive, not to claim targeted context always saves tokens.

The full replay estimate sums the exact serialized transcript prefixes at each scripted assistant call, including all previous tool responses. This assumes a simple full-history client; actual providers can cache or summarize state and add chat framing. The receipt also counts authored output messages and a simulated failed public submission plus revised answer where a public failure is available. For example, the cold trial's one-revision input replay is 2,869 whole vs 7,722 targeted. A held-out-only failure is **not** used as retry feedback.

All three authored solutions passed the full reference program tests and held-out assertions. Three deliberately defective solutions were rejected: Fibonacci can pass the public demo but fail the unseen argument cases; an off-by-one clamp fails the reference application output; a partially completed broad edit fails scope. The held-out grader covers 19 signed/overflow Fibonacci values, 29 multi-project clamp assertions (including both consumers, empty arrays and extremes), and 41 broad-domain assertions. Old test functions and every non-target definition remain untouched. No task was solved by a model in these measurements. The measurements count public local tokenizers; they are **not Claude token counts, API billing, model accuracy, or tokens spent per actual correct AI edit**.

See the [complete receipt](../benchmarks/ai-edit-efficiency/verification.json), including `cl100k_base` counts, exact packet digests, and separate public/held-out verdicts.

## Recommended adaptive initial policy (separate from measured arms)

The controller can count canonical source locally without sending it to a model. When the task provides a known target, construct both runnable candidates locally and send the smaller *sufficient* packet; count all additional retrieval if direct callers/tests require expansion. When the task is explicitly cross-cutting, begin with the full source. When target location is unknown and the entire available project comfortably fits the common input budget, begin with full source rather than indexing each consumer separately. Use filtered index search for larger cold projects and switch to full once accumulated lookup plus retrieval exceeds full-context size. This policy only uses accessible input and task scope, not the authored answer or hidden tests. For these small fixed fixtures it would recommend focused/whole/whole respectively. This is a design recommendation, not another measured model trial.

## Reproduce or export the blinded packets

```sh
python3 -m pip install tiktoken==0.12.0
python3 benchmarks/ai-edit-efficiency/edit_benchmark.py \
  --manifest /tmp/niral-edit-packets.json --output /tmp/niral-edit-result.json
python3 -m unittest discover -s tests -p test_edit_efficiency_benchmark.py
```

The first command and initial tokenizer lookup may download public dependency/vocabulary bytes. Counting is local; source is never uploaded. The manifest contains the exact initial event arrays, task/fixture hashes, identities of the scripted retrieval turns, packet hashes, and the grader-contract hash. It does **not** contain answers, held-out assertions or results. Use `json.dumps(packet, sort_keys=True, separators=(',', ':'), ensure_ascii=True)` as the text to send if reproducing the measured initial packet serialization. Only the designated runner should have access to the fixtures module or answers. The deterministic retrieval choices are curated; do not interpret them as measured model retrieval recall. One-shot packet counts represent prebaked packets; replay counts describe a separate hypothetical interactive client, not API reports.

## Import a real trial ledger without calling a model here

The benchmark contains no SDK for inference. For a separately authorized model run, pre-register the number of repeats, run **both arms for all three cases**, randomize/counterbalance arm order, use fresh independent contexts and log all calls (including failed/abandoned calls, fallback, and retries). Keep revision, model, reasoning setting, temperature and seed matched for each pair; use null for unsupported temperature or seed. The fixed budget per arm is 8 calls, 2048 output tokens per call, 4096 total output tokens. Enforce it in the runner. If a run exceeds the budget, still record every billed call; grade it as a failure. Exclude hidden tests/answers, do not offer held-out-only failure hints, and do not select the successful runs after seeing results. A paid or quota-limited run requires separate user authorization.

Use a caller-attested JSON ledger with:

- `format: 1`, `manifest_sha256`: SHA-256 of the canonical exported manifest **without** its trailing newline, `planned_repeats` (positive integer), `provenance`: `provider_usage_attested` for actual exported provider records or `offline_mock` for synthetic trials.
- `trials`: all six records per repeat. Each has `case` (one of the manifest case names), `arm` (`whole` or `targeted`), `repeat` (1-based), `packet_sha256`, `settings` and `calls`.
- `settings`: object with `provider`, `model`, `revision`, `reasoning_effort` (exact strings), `temperature` (number/null), `seed` (integer/null), and the exact `budget` object from the manifest.
- Each call has a globally unique `request_id`, `status` (`retrieval`, `fallback`, `retry`, `error`, or `submission`), and `usage` with nonnegative integer `input_tokens`, `output_tokens`, `cached_input_tokens` and `reasoning_output_tokens`. Cached input and reasoning output are subsets of their inclusive totals; they are not added twice. Use provider-reported zero only when confirmed (unknown is not zero); normalize providers' counters to these semantics and preserve the underlying receipt.
- Every submission also has the candidate exactly as returned in the agreed structured form. If an API call failed to produce parseable output, supply an invalid candidate object for that submission, or log `error` if it was a transport/API failure. Record all attempts. Final submitted candidate determines correctness; earlier failed attempts still cost tokens. A trial with no submission is a failed trial.
- The imported usage is **not independently verified**; the digest and matched metadata validate the claimed protocol and complete paired coverage, not the authenticity of provider billings or trial isolation.

```sh
python3 benchmarks/ai-edit-efficiency/edit_benchmark.py \
  --import-ledger /tmp/trusted-ledger.json --output /tmp/trusted-results.json
```

The importer regrades every submitted candidate and reports success counts, all usage totals (including failed trials), and total input+output tokens per successful trial, including failures, or null if none succeeded. It does not collapse cached tokens into dollars or infer unsupported usage. The receipt explicitly identifies offline mock versus caller-attested usage.

**Security:** this is a trusted-code benchmark, not a code-execution sandbox. Niral programs can loop forever or exhaust resources. Run external candidate code only after review in a suitable isolated machine. The grader restricts candidates to fixed numeric functions, unchanged signatures, no new foreign/runtime/string/print effects, and a fresh temporary copy with per-command timeouts, but that is not a complete execution-safety boundary. Do not feed the hidden test output back to the model. Use the public-only gate (`--grade CASE --candidate /tmp/candidate.json --public-only`) before revising, and the full grade offline after the final submission.
