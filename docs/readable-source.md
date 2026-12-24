# Readable, tokenizer-aware Niral source

Niral's binary and native forms still use stable numeric function IDs and slots. The reference frontend now optionally accepts human-readable names. This is a source feature, not a different runtime or type system.

```text
:names
@<i:21,d:22>:bound(values:a,key:t,upper:b)i{
 lo:=0;hi:=l(values);
 ~lo<hi{
  mid:=lo+(hi-lo)/2;
  ?values[mid]<key||(upper&&values[mid]==key){lo=mid+1;}:{hi=mid;}
 }
 ^lo;
}
@<i:31,d:32>:first(values:a,key:t)i{
 pos:=bound.t(values,key,F);
 ?pos<l(values)&&values[pos]==key{^pos;}^-1;
}
```

One body for the binary search and one body for its generic caller now serve integers and doubles. The caller can use `first.i(integers,4)` or `first.d(doubles,4.5)`; numeric `@31` and `@32` remain equivalent. The compiler resolves the selected specialization at compile time. No dynamic dispatch, boxing, hidden allocation, new wire tag, or runtime library is introduced by the names.

The complete runnable [named-search example](../examples/named-search.nr) prints 1, 2, 1, 2 (one line each), and passes its two embedded tests under checked ownership. Try `python3 niral.py run examples/named-search.nr --ownership checked`.

## Syntax and scoping

- Start the source file with `:names` (comments/whitespace before it are allowed). In this opt-in mode, name each nonempty parameter as `parameter:type`, separated by commas. The function's numeric ID is mandatory and an optional colon name follows it: `@7:scale(value:d,factor:d)d=value*factor`.
- Use `count:=0` or `count:i=0` for a local declaration, `count=2` for reassignment, and `count+=1` for local compound assignment. `-=`, `*=`, `/=`, `%=` use existing typed arithmetic and evaluate the RHS once. Array-element compound assignment is deliberately unsupported rather than duplicating evaluation of an index expression.
- Names are ASCII identifiers (1–64 characters). Names are scoped to arguments and lexical blocks; duplicate/shadowing declarations and use outside a block are errors. The initializer is checked before its new name enters scope. The same name may be used in two disjoint branches. Type checking and checked ownership use exactly the concrete numeric AST. Numeric slot IDs are assigned deterministically in declaration order, so inserting locals can renumber later slots; stable public **function IDs** remain explicit.
- Call ordinary aliases with `scale(value,factor)`; numeric calls such as `@7(value,factor)` also work. Alias resolution handles forward calls and recursion. Reserved built-in function names cannot be used as function aliases; scalar/array type spellings can still be local names when not called.
- Generic aliases use `.i`, `.d` or `.b` to select a declared concrete alias. Inside a type template, `.t` selects that template's current scalar type; it may call another compatible type family. A missing declaration or incompatible concrete call is rejected. There is no call-site type inference, multiple parameters or trait system. The older `self(...)` template call is still supported.
- A named file uses names rather than raw `$0` local slots. Other files may retain the original numeric syntax. Local aliases belong to the source file. Across project modules, either declare numeric import IDs or use [explicit named source imports](stdlib-v02.md); ordinary `--lib` boundaries still use numeric IDs. Manifest exports and package locks keep their existing meaning. Bare source aliases do not turn private functions into imported exports.
- Keep normal Niral array/record constructors, checked indexes and explicit releases. Named syntax does not make Niral automatically collect memory or allow unchecked ownership moves.

## Inspect and patch

```sh
python3 niral.py index search.nr --query first
python3 niral.py inspect search.nr first.i
python3 niral.py edit-context search.nr first.i
```

The JSON index exposes `named.alias` and `named.source_sha256`; the edit-context includes the exact original declaration as `named.definition`. For templates, `generic` also describes all sibling IDs and affected tests. Project inspection accepts a qualified alias such as `module.first.i` in addition to existing exports or numeric IDs. If two separately supplied libraries reuse a source alias, use a numeric/qualified ID instead. Canonical `inspect --tiny`, `edit-context --tiny`, packed output and unpacked output still use ordinary numeric definitions; the named source spelling is not stored in the packed AST.

Use the **whole named declaration** with `--definition`, preserving explicit IDs, aliases, signatures and generic variants:

```sh
python3 niral.py patch search.nr first.d \
  --expect <named.source_sha256> \
  --definition '<complete @<...>:first(...) declaration>'
```

Do not include another `:names` header in that replacement. Named expression-only patches are rejected. The exact merged source is reparsed; a project patch also rechecks its linked graph and original versions/locks. Shared template edits affect all declared concrete variants. The digest covers the original spelling, while the regular structural `sha256` still refers to the concrete function AST. A packed file has no source alias to edit, so its numeric IDs remain the way to select a function.

## Measured results

For the **exact three fixed cross-language fixtures**, o200k_base counts (numeric → named); each pair uses the same instructions and code regions:

| Fixture | Raw library source + metadata | Whole packet, no card | Whole packet + syntax card |
|---|---:|---:|---:|
| Search | 229 → 168 | 409 → 353 | 498 → 456 |
| Sensor rolling mean | 308 → 275 | 526 → 500 | 615 → 603 |
| Shared two-consumer project | 364 → 361 | 682 → 714 | 771 → 817 |
| **Three-fixture total** | **901 → 804** | **1,617 → 1,567** | **1,884 → 1,876** |

The fixed set's raw source is 10.8% smaller, but full input with syntax cards is only 0.4% smaller if all three are named. Selecting the cheaper sufficiently complete format **locally before sending input**, named for search/signal and numeric for the project, gives 1,830 tokens instead of 1,884 (2.9% lower). The search library itself saves 26.6% raw and now has 168 tokens, compared to Rust's 172 on the fixed previous comparison. Its no-card whole input is 353 vs Rust's 349, but its Niral-card input remains 456. Do **not** claim Niral wins overall against Rust or Python.

The independent demo (canonical numeric source, same seven tests, not one of the three cross-language cases) confirms semantic equivalence but not a whole-prompt saving: raw 251 → 246, full without card 414 → 416, with card 503 → 519. Keep the numeric form there if prompt size is the only goal.

For cl100k_base the three fixed raw counts total 897 → 802 (10.6% smaller), whole packets 1,600 → 1,552, and complete card packets 1,864 → 1,861. Adaptive complete packets total 1,813. Matched focused packets also improve without syntax cards (o200k_base 1,475 → 1,448), but naming all files with cards increases the focused total from 1,742 to 1,757. The complete receipt retains all forms rather than only favorable rows.

These are actual local text encodings using public tiktoken vocabularies, **not** measured Claude tokens, billed requests, model comprehension or edits-per-token. Both syntax forms retain all algorithms, required project manifests and source-file region labels from the fixed [seven-language comparison](cross-language-ai-editing.md). No library bodies disappear from one arm. Both raw source and full packets (including each form's syntax card) are reported. Small modules can cost more with a named header; choose a sufficient lower-cost source form instead of assuming all names save tokens.

**Equivalence:** all three library rewrites produce identical ordinary packed AST bytes to their fixed numeric source libraries. Actual named-source and packed builds match on 900 search, 784 signal, 64 project baseline and 64 edited-project independent scalar outputs. Their source/packed executables are byte-identical. The fourth demo's named, numeric and packed executables agree at all five optimization levels and pass all seven embedded tests. Legacy control verification preserves 46 native/packed images, an additional 16 eight-worker images, both validated shaders and the exact 79,227-byte native bootstrap.

The strongest gain here is **compositional generic calls**: one named family can call another with `.t`, removing four separately spelled wrappers from search without hiding a library. Named numeric loops and compound assignments provide smaller additional wins. Standard-library reuse remains the larger opportunity for general-purpose workloads.

Run `python3 benchmarks/readable-source/verify.py --baseline <exact-parent> --output /tmp/readable-result.json` with the same optional local tokenizer, native compilation and SPIR-V tools as the prior controls. The [receipt](../benchmarks/readable-source/verification.json) records exact per-case bytes, both encodings, native source/packed checks and CPU/GPU/bootstrap controls.

The optimizing reference frontend supports this named syntax. The native stage1 frontend intentionally retains its earlier numeric subset and the shipped self-hosting compiler is unchanged. Use the reference frontend to produce ordinary packed numeric functions when names or new generic composition are needed.
