# Checked literal-only edit context

Use this opt-in scope when the requested change is strictly one existing
numeric or boolean literal in a known named declaration (including the
entry script). It is not a replacement for the normal dependency-closed
editing context.

```sh
python3 cicada.py ai-context meter.cicada --ownership checked \
  --mode literal --target 0 --json --model-payload

# The host keeps the exact selected source digest and original input
# snapshot checksum from the complete JSON packet; only model_text goes
# into the model's prompt.
python3 cicada.py patch meter.cicada 0 --ownership checked \
  --expect-context "$SNAPSHOT" --expect "$TARGET_SHA" \
  --literal-only --replace '["limit:=750","limit:=700"]'
```

The view includes exact target source, exact explicitly included
declarations, full impacted embedded tests, directly called reviewed
locked API contracts, and actual signatures/current effects of omitted
direct helper bodies and transitive caller bodies. Generic families
remain one authored declaration. Caller uses are linked expressions,
not surrounding flow or behavioral summaries. The model sees the same
syntax and ownership card for every retained source form, plus the
scope and explicit omitted-body counts. Possible writes, print and argc
effects do not prove purity, nonallocation, termination or absence of
traps. Transitive helpers may be absent. External tests are not indexed.

The literal edit guard first uses the existing exact snapshot and target
digest checks. It compares lexical token streams of the supplied
`[old,new]` body fragment, requiring exactly one changed numeric or
boolean token of the same literal type and preserving all surrounding
bytes, including whitespace/comments. It then applies the established
unique exact token-aligned body patch; that checks signature and
declaration boundaries, unaffected declarations, and neighboring tokens.
The guard additionally compares the old/new lowered function shapes
(in every selected generic variant), requiring all nonliteral AST
attributes unchanged and some actual scalar literal change. Numeric
function IDs are not scalar literal expressions. The normal checked
ownership/type validation, linked-root preflight and atomic source write
still apply. A syntactic sign is a separate operator, so this narrow
mode does not change signs, introduce arithmetic, substitute calls or
change two separate literal occurrences.

These restrictions don't establish that a literal change is correct
for a particular task; a changed array length, index, or threshold can
still cause a trap or alter behavior. If the requested change depends
on an omitted function's behavior, retrieve with
`--mode slice/focused/whole` or `--include SYMBOL` and
`--expect-context "$SNAPSHOT"`, using the original full syntax guide
if needed. For broader edits, use the usual general guarded fragment
patch. Validate appropriate embedded and external tests before accepting
behavioral changes.

Existing default human views, normal JSON/model views and ordinary patch
semantics are unchanged. The mode must be chosen explicitly by the host;
it does not guess whether a request is eligible. If the selected
declaration is nearly the entire program, the ordinary compact whole
view can be cheaper. A host that already knows a task is literal-only
can compare both adequate retrieval sizes locally and choose the
shorter, while still applying the literal guard. An unknown target
requires ordinary catalog discovery or a whole-context read; neither is
free.

## Measurement

The [reproducible benchmark](../benchmarks/literal-context/measure.py)
checks the actual legacy model packets against the pinned parent
compiler, the same reference tasks and exact source patches, and native
and packed results. Its [receipt](../benchmarks/literal-context/verification.json)
separates known-target inputs and replies, cold catalog selection,
one-shot cold whole retrieval, and a literal-view attempt followed by
full retrieval. Retained-history variants re-charge prior turns as
model-visible context. Host selector hashes and path metadata remain
outside the model only in both compared routes. No model inference,
actual success-rate estimate or billing claim is made.

A broad change to a calculation or call is not a literal patch.
The benchmark verifies three such earlier edits are rejected by the
new guard and then successfully applied using the original full
focused view, charging both requests. This is an explicit, constrained
additional retrieval option; it does not claim every editing task
can be solved with less source or that the entire program is shorter.

On o200k_base the best eligible known-target view for the unchanged
combined meter task falls from 1,113 to 542 complete tokens (including
the reference edit); cold retrieval with catalog selection costs 674
versus the parent's best one-shot whole retrieval at 1,119. cl100k_base
is 1,105 → 539 known-target and 1,110 → 670 cold. The previous readable
meter falls from 1,100 to 519 known-target. The explicit ranking and
catalog reports fall from 570 → 384 and 665 → 409. On the independent
compact sensor report the existing full view remains cheaper at 508
tokens; the literal-only view would cost 552. The original 682-token
meter source (648 in its existing formatted control) is unchanged.

For the unrelated search, signal and shared-air broad edits, the
charged cold literal attempt and focused fallback costs 1,057, 1,311
and 1,304 tokens, versus the original best cold costs of 462, 660 and
596. Thus the extra scope should be reserved for tasks actually
eligible for it. The receipt also charges retained conversation
history, which can cost substantially more than separate requests.
