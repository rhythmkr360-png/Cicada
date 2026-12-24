# Run Niral directly as a script

A small executable no longer needs a header, boilerplate function or explicit successful-exit return.

```text
for j in 5{!j;}
```

Save this exact line as `count.nr` and run:

```sh
python3 cicada.py run count.nr --ownership checked
```

It prints 0, 1, 2, 3 and 4 on separate lines. The compiler constructs an ordinary `@0()i` entry and appends an implicit integer 0 return when execution can reach the end. The equivalent older spelling is:

```text
:names
@0()i{for j in 5{!j;}^0;}
```

The parsed executable AST is identical. This is still Niral's existing language, with braces, semicolon-terminated statements, `!` for printing, checked typed arrays and explicit ownership release. This feature is not Python syntax, a new interpreter or automatic garbage collection.

## Source selection and helper declarations

- A file without an initial `:names` header that starts with a named executable statement (identifier, `!`, `?`, `~`, `{`, `^`, or named `:use` in a project) opts into named script parsing. Initial whitespace and line comments do not affect the detection. Files starting with the original numeric `@` or `&` declarations keep their legacy parser; empty/comment-only input does not gain an entrypoint.
- Named helper or test declarations can precede the script. Start with an explicit `:names` (or a project named import) when declarations come first. All declarations must appear before executable top-level statements. Named top-level `@ID(...);` calls are recognized by the absence of a return-type declaration.
- A file that already defines `@0` cannot also add a top-level script. Explicit named and numeric programs need no changes. A top-level implicit entry is not created in a declaration-only file.
- A script's top-level lexical environment belongs to its implicit function. Nested branches, blocks and counted loops retain ordinary scope and type rules. An explicit `^code;` exits the script with an integer code; a branch that returns on both sides does not get unreachable generated trailing code.
- In a project, authored source scripts may appear only in namespace 0 (the root module). Named project imports still require the normal declared module/export access. Other modules remain ordinary declarations; a source script cannot be passed as `--lib`. Packed artifacts contain only the traditional numeric AST and thus do not carry the source-only implicit-entry marker.
- An ordinary declaration does not insert cleanup on behalf of an owner. With `--ownership checked`, an unreleased aggregate, use-after-move/release, or invalid index still fails under the same checker/runtime. Use [lexical `using` owners](scoped-cleanup.md) to opt into generated releases. For an ordinary owner, for example:

```text
v:I=map j in 5:j*j;
!v[4];
f(v);
```

This prints `16`. The explicit release remains mandatory.

Here is a named helper and a top-level script together:

```text
:names
@1:square(v:i)i=v*v
for j in 4{!square(j);}
```

Named tests can also precede the script. A checked source snapshot and the script's authored source digest support focused context, whole context and exact guarded fragment patches for `@0`. The patch must preserve its implicit-entry declaration boundary; it cannot silently convert the script to another function. `pack` and all existing native build levels retain the equivalent explicit `@0` AST; the historical native stage-1 subset parser does not learn this new source grammar.

## Measured examples

Exact source strings as shown, using o200k_base:

| Program | Niral explicit wrapper | Niral script | Python |
|---|---:|---:|---:|
| Count to 5 | 20 | **9** | 11 |
| Sensor summary | 69 | 58 | **37** |
| Helper and weighted total | 43 | 35 | **25** |
| **Total** | **132** | **102** | **73** |

The separate Python sensor implementation using the equivalent loop instead of list filtering/summing is 48 tokens. The Niral script removes 30 source tokens (22.7%) from these exact examples. Its counted loop is now shorter than the Python text. Larger Python examples remain shorter because built-ins and comprehensions often replace handwritten folds, type declarations and explicit lifetime steps.

The complete model-facing input plus correct scripted fragment output across these scripts changes 813 → 825 tokens rather than improving: the additional script-mode explanation costs slightly more than removing the wrapper in this version of the context formatter. Python's assumed-familiar plain source context plus the same edit instruction and correct output is 268 tokens. Exact host selector metadata is counted separately (277 script, 278 explicit, 268 Python). These are not actual model token-usage or correctness measurements.

All three baseline/edited scripts yield identical native images and packed ASTs to their respective explicitly wrapped Niral versions at `-O0/-O2/-O3/-Os`; Python's outputs independently match the oracle. Historical 46 native/packed controls, 16 eight-worker images, two SPIR-V shaders and native stage1 all remain byte-identical.

The [benchmark](../benchmarks/scripts/measure.py) reproduces both ordinary source spellings, the exact Python examples, checked before/after reference edits, and the independent outputs. The token counts use local tiktoken 0.12.0; no AI model or billed request was used. It also verifies 24 independently seeded sensor conditions, including empty inputs and negative readings, with 48 outputs per language.

```sh
python3 -m unittest discover -s tests -p test_scripts.py
python3 benchmarks/scripts/measure.py --baseline PATH_TO_PINNED_PARENT --output /tmp/scripts.json
```
