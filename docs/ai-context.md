# Compact, snapshot-bound AI editing context

```sh
python3 niral.py ai-context packages/sequence.nproj --ownership checked
python3 niral.py ai-context packages/sequence.nproj --ownership checked \
  --target app.@0 --mode focused --json --model-payload --metric o200k_base
```

This command validates the real project and package lock, then creates a **read-only context view** for an edit. It is not a new file format, parser, or compiler backend. Existing packed ASTs, source projects and local locks remain the authority.

## Context choices

- `--mode whole` includes every application declaration, actual import/export mappings and required dependencies. `--mode focused --target module.export` follows the target, **all its concrete generic siblings**, reverse callers (including transitive application consumers and embedded tests), and forward dependencies. It deduplicates the actual authored declaration rather than printing the same instantiated template multiple times. Whole source bodies retain original bytes in the structured output; a focused view includes authored declaration spans, the file's header/uses and preceding trivia. It is not guaranteed to be standalone executable source.
- Repeat `--include module.alias` to retrieve a related function and its dependencies **without** claiming it is an edit target. Repeat `--target` to specify multiple actual edit targets. `--mode auto` (default) constructs the two sufficient candidates locally and selects the shorter; without known targets it uses whole application context. Bytes are the default preflight metric. Explicit `--metric o200k_base` or `cl100k_base` uses optional local tiktoken (first vocabulary lookup may download public bytes). It does not call a model.
- `--mode catalog` lists actual signatures/IDs/names, with no source bodies. A cold caller can inspect that, retrieve chosen targets with the same snapshot, or choose the whole view. If an app is small or a change crosses many functions, whole context often costs less than discovery plus focused retrieval.
- By default `--library interface` substitutes concise **versioned semantic API contracts** for necessary called, read-only std 0.2.0 exports from the exact reviewed package + source + descriptor hashes. The contract includes required sorted/non-NaN input, empty cases, explicit concrete variants, overflow, ownership, mutating/readonly behavior and fresh-result requirements as appropriate. No contract is selected merely by a matching package name/version: an altered-but-relocked library or an unknown dependency falls back to its actual needed source. Unused package code is marked omitted, not passed off as reviewed behavior. `--library source` follows actual bodies, and in whole mode includes **all** package function/test bodies. A targeted pinned library is shown as read-only source, not hidden behind its interface.
- For multiple project roots sharing a directory, pass `--also other.nproj` (repeatable). Shared module declarations are shown once, and caller impact includes both root graphs. Combined roots with conflicting module identities or incompatible pins are rejected; use distinct root module names or retrieve separately. Local module IDs stay local (two different root modules can each use namespace 0).

## Model payload versus machine provenance

The model route now defaults to a [compact, source-specific guide](compact-guide.md). Use `--guide full` to recover the original model card; ordinary human text and the host's exact data are unchanged.

The default text includes the exact 256-bit snapshot checksum, semantic topology, compact authored source, used API signatures with concrete IDs, a syntax/ownership reminder, targets, affected functions/tests and explicitly omitted material. It is a complete human-readable retrieval packet, not the original file bytes.

`--json` adds a structured machine envelope: exact snapshot digest, target source/template/linked-AST digests as appropriate, affected IDs, module namespaces and descriptor paths, package pins, concrete export signatures, source blocks, and both `text` and `model_text`.

A host that keeps the envelope outside model context can use **only the semantic `model_text`** and enforce the stored snapshot when applying a model edit. This view preserves the task-relevant source, imports/exports, explicit consumers/tests, checked ownership rules, generic variant signatures and all required API contracts. It avoids feeding the model random snapshot hex, redundant concrete package implementation IDs and repeated descriptor provenance; type family signatures use equivalent exact `A,t` notation. If the runner passes the entire JSON/model output to the model, those transport tokens still cost money. `--model-payload --json` makes auto's preflight choose for this model-visible field, not the larger human-readable text. Never claim savings from machine-only fields unless the host actually retains them externally.

The separate `--exact-inputs` auditable JSON contains base64 of **every verified input byte**, including the original project manifest, descriptors, source/packed files, exact package manifests and locks, with per-file SHA-256 and snapshot digest. This is a machine transfer/audit form, not a token-efficient model prompt. The digest commits to paths relative to the root, the exact bytes, the chosen ownership mode and format; identical relocated snapshots reproduce it. The ordinary compact view cannot reconstruct omitted source or original lock bytes.

## Narrow fragment edits

For one checked, editable named declaration, `--mode slice` keeps its full authored body and dependency closure but replaces other affected caller implementations with current signatures, effects and direct call-use excerpts. Embedded affected tests remain visible. `--mode slice-catalog` lists only selectable named source targets (no bodies). Both are explicit opt-ins; existing `auto`, `focused`, `whole` and `catalog` modes retain their original behavior. See [checked edit slices](edit-slices.md) for the exact limits, fallback and measured discovery costs.

When a retained named declaration contains [lexical `using` owners](scoped-cleanup.md), its source packet includes the cleanup syntax reminder and the entire checked ownership mode remains bound to the snapshot. Packed inputs already contain explicit releases; the source-only lexical marker is not in NRL1.

For a known single-scalar-literal change, the opt-in [literal-only context](literal-context.md) can retrieve just the target and impacted tests with explicit helper/caller summaries. The guarded patch changes exactly one scalar literal and will not accept a broader source edit. This is not a substitute for a complete behavioral context.

## Safe apply and follow-up

Preserve the snapshot string returned by the host, and use it on later reads and patches:

```sh
python3 niral.py ai-context report.nproj --also calibrate.nproj \
  --ownership checked --target math.nonnegative --expect-context SNAPSHOT
python3 niral.py patch report.nproj math.nonnegative --also calibrate.nproj \
  --ownership checked --expect-context SNAPSHOT --definition '...'
```

A stale source, dependency, manifest or lock invalidates the digest. For multiple roots, use the same root set and ownership mode; the patch preflights the proposed bytes against **each** included consumer, checks their input bytes again and only then writes the single target source file. Named/generic source changes keep IDs and aliases and respect locked packages. In addition to the whole shared definition, named source supports [exact guarded body-fragment patches](fragment-patches.md) with both snapshot and source digests. Packed input has canonical numeric source projection only. A single-root bound patch can also use the existing per-target `--expect` digest from JSON. A library package remains read-only even if retrieval shows its bodies.

An embedded dependency graph isn't a proof of behavioral correctness. External tests, fixtures, generated code or a consumer not in the supplied project roots can still matter. Run the relevant full suites after editing; when a proposed task changes unseen code, retrieve whole/source or the requested related functions instead of guessing.

## Measured comparison

With o200k_base, exact complete prompt totals (same task/contract header included):

| Fixture | Previous warm concise-card whole | New complete text whole / focused | New semantic model payload whole / focused |
|---|---:|---:|---:|
| Search | 486 | 648 / 603 | 512 / 472 |
| Sensor smoothing | 642 | 814 / 758 | 645 / 588 |
| Shared air-monitor project | 863 | 783 / 780 | 619 / 611 |
| **Total** | **1,991** | **2,245 / 2,141** | **1,776 / 1,671** |

Whole **model payload** is 10.8% smaller than the previous warm concise-card packets; matched focused payload is 19.0% smaller than the previous detailed-card focused total (2,063). Full text including visible snapshot/provenance is larger than the previous warm prompt, but 45.5% smaller than the previous complete checkout concise-card total (4,116). Actual raw vendor audit, with every original input byte shown as text, is still 11,733 tokens; a whole semantic library-source view costs 9,280. Cold model catalog plus focused input totals 4,030, so the auto policy prefers whole when no target is known. With cl100k_base the analogous prior warm whole 1,971 becomes 1,761 model-visible, and prior focused 2,043 becomes 1,660. Complete human text totals 2,230/2,133.

For fair envelope comparison, the same original seven-language fixtures now also get one plain file header per file, content hash and the identical task/contract text, without assumed extra syntax/API cards for common languages:

| Language | Matched plain whole | Matched plain focused |
|---|---:|---:|
| Python | 960 | 906 |
| JavaScript | 1,122 | 1,060 |
| Go | 1,199 | 1,104 |
| Rust | 1,221 | 1,126 |
| C++ | 1,429 | 1,315 |
| Original numeric Niral | 1,439 | 1,328 |
| C | 1,720 | 1,544 |

The new Niral semantic payload includes explicit syntax/ownership, verified API contracts and caller metadata not present in the plain-file baseline; 1,776/1,671 is **not** lower than Python or Rust. Compact typed retrieval reduces real overhead without establishing universal Niral token superiority.

The old complete benchmark receipts remain unchanged. This comparison uses the exact same three task descriptions, behavior contracts, app source implementations and independently checked oracles. For each original language it also counts an identical plain compact file envelope with content digest and matched full/focused source roles. A cold catalog plus focused packet is charged separately, not assumed to be a successful free search. For Niral's latest std implementation both the full context text and host-held semantic model payload counts are retained with syntax and used exact API contracts. Full library-source and exact raw vendor/lock audit counts demonstrate the cost when every dependency body or original byte is needed. No other language's std implementation is expanded in its warm comparison; a cold vendor audit would need analogous inputs for each language.

### Verification

All fixed std 0.2 application implementations still produce 900 sorted-search, 784 sensor-smoothing, 64 shared-project and 64 capped-reference-edit scalar outputs matching independent oracles. Exact-input export reconstructs a relocated project snapshot with the same digest and byte-identical packed ASTs for each root. The separate broader fixture uses the older telemetry/std packages with two distinct root module identities; **no** trusted standard summary is available there, so its real called source is shown. Both existing consumer outputs match (report 2,3,80,91; lookup 1,3,4,-1), and whole/focused model views both cost 1,075 because both consumers and their relevant tests/dependencies matter. Its exact all-input audit costs 2,752 tokens. This is a useful negative control against claiming all focused retrieval is cheaper.

Six dedicated tests cover named family deduplication, transitive caller/test impact, altered locked-code fallback, exact snapshot reconstruction and packed sources, ambiguous module roots, and rejecting a proposed shared edit that compiles in its first project but breaks the second. Historical verification preserves 46 native/packed controls, 16 additional eight-worker images, both independently validated SPIR-V shaders and the byte-identical 79,227-byte native stage1 bootstrap.

```sh
python3 -m unittest discover -s tests -p test_ai_context.py
python3 benchmarks/ai-context/measure.py --baseline PATH_TO_PINNED_PARENT --output /tmp/ai-context.json
```

The benchmark uses public tiktoken encodings, not any measured Claude/model tokenizer usage, model correctness rate, or billing. See the [full receipt](../benchmarks/ai-context/verification.json) for exact counts, source/packet hashes, roundtrip packed evidence and historical compiler controls.
