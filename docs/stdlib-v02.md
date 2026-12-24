# Generic standard library 0.2 and explicit source imports

```nr
:names
:use seq;
:use num;
@0()i{
 values:=I(3);values[0]=1;values[1]=4;values[2]=4;
 !seq.count.i(values,4);              # 2
 result:=num.checked_sum(values);
 !i(result[0]);!result[1];            # 1, 9
 f(result);f(values);^0;
}
```

The sequence/count, array copy, arithmetic and search algorithms are **ordinary authored Niral modules**. Nothing is hidden in a compiler special case, network service or workload-specific builtin. The existing checked ownership, native backend and packed AST remain exactly the same. Try `python3 niral.py run packages/sequence.nproj --ownership checked`. It prints 2, 1, 10, 6, 17 from inventory search, checked sum, slice and fill, plus the original unchanged total. Its 13 embedded tests cover both the older and new APIs.

## Versioned setup

Keep `std@0.1.0` if using old packages (such as telemetry 1.0.0); its manifest, files, lock bytes and exports remain unchanged. Copy [std-v2](../packages/std-v2/) into a directory beneath your project's root. The new package has the same package name `std`, new version 0.2.0, identical original four library files and two additional modules named `seq` and `num`. A single project may pin only one exact version. No hidden globally installed library or implicit relocking.

```json
{"format":1,"modules":{"app":{"id":0,"file":"app.nr"}},"packages":{"std":{"path":"std-v2/std.npkg","version":"0.2.0"}}}
```

After reviewing the files, run `python3 niral.py lock app.nproj --ownership checked` once. Commit the generated `app.nlock` alongside the manifest and dependencies. Ordinary build/check/run validates the same exact pinned snapshot. [Local package rules](local-packages.md) and source/project limits still apply.

## Named source imports

After the optional `:names` header, declare source imports immediately before your function definitions:

```nr
:names
:use seq;
@<i:1,d:2>:lookup(v:a,key:t)i=seq.first.t(v,key)
```

Each `:use module;` authorizes qualified calls to that linked module's explicit public exports, not its private aliases or transitive imports. `module.export(x)` calls that exact named export, and `module.family.i(x)` selects the explicitly exported name `family_i`. Similarly for `.d` and `.b`; inside a generic template `.t` uses the current specialization. For a concrete non-family export ending in `_i` either spelling is equivalent. There is no implicit import, overload selection or runtime lookup. Generic family selectors still use explicit concrete export IDs; source import references are linked before whole-program checks and ordinary code generation.

- Only `.nproj` projects authorize these declarations. A standalone named `.nr` must stay standalone or obtain a manifest. Packed output flattens references to the usual concrete IDs.
- Existing direct numeric imports defined in manifests work alongside source imports. Source imports cannot duplicate module declarations, conflict with local function aliases, import nonexistent modules or introduce module cycles. Even unused declarations count as dependency edges. Package modules can use only sibling modules or packages they explicitly require, never application code or private exports. Type and borrow mismatches are rejected.
- Lock checks treat `.nr` bytes (including imports) as part of the pinned input. A module cannot silently add a dependency through a named import. A named app function can be patched with its whole definition, and the full graph is revalidated; package files remain frozen until explicitly reviewed and relocked.
- Inspect/index/edit-context operate on linked IDs, with exact authored source and source imports in origin records (`source_uses`, `source_import_ids`). For these declarations, `origin.local_source` is a diagnostic numeric-slot rendering that may contain a qualified source call; use `named_source` plus the recorded source uses to edit. Flattened canonical code still has only concrete numeric calls.

## Standard library contracts

`seq` works on scalars `.i` (signed 64-bit), `.d` (binary64) and where specified `.b` (boolean); the suffix determines the corresponding typed array. All arguments are invocation-scoped borrows. Any returned array or record is a **new owner**, including empty copies and checked-operation results. Release it explicitly, or transfer ownership according to the checked rules.

| Family | Parameters / return | Variants | Meaning |
|---|---|---|---|
| bound | (array,key,upper:b) → i | i,d | Sorted nondecreasing input, binary search; lower bound if false, upper bound if true. Empty returns 0. |
| first | (array,key) → i | i,d | First equal position, or −1; sorted input. |
| contains | (array,key) → b | i,d | Membership on sorted input. |
| count | (array,key) → i | i,d | Number equal on sorted input. |
| copy | (array) → array | i,d,b | Independent same-length copy. |
| fill | (array,value) → i | i,d,b | Mutate the borrowed array in place; returns length. |
| slice | (array,start:i,end:i) → array | i,d,b | **Copy** of half-open interval clipped to the array; reversed or entirely nonoverlapping interval is empty. Accepts signed indices even at both extremes, no Python negative-from-end semantics. No escaping view. |
| sum | (array) → scalar | i,d | Ordered sum from zero; i64 wraps, binary64 has its usual rounding/overflow. |
| min / max | (array,fallback) → scalar | i,d | Extreme value, first occurrence if equal; empty returns supplied fallback (not compared to nonempty values). |
| count_above | (array,key) → i | i,d | Strictly greater than key, unsorted permitted. |
| clamp | (array,lo,hi) → array | i,d | Return a separate same-length copy clamped between endpoints in either order. |

The binary search and ordered numeric comparison functions require non-NaN inputs (finite values for the documented fixture contracts); ordinary comparison semantics are not a total order over NaNs. Sum is neither compensated nor arbitrary precision. No claim of parallel execution or vectorization from the library API alone.

`num.min`, `num.max`, and `num.clamp` also have scalar `.i` and `.d` variants. Endpoints in either order are accepted by clamp. `num.checked_add(left,right)` takes signed i64 and returns a fresh `r(bi)` of (success,value), or (false,0) on overflow. `num.checked_sum(array:I)` similarly detects overflow at the **first** unrepresentable prefix in sequence order. It never returns a mathematically cancelled total after an earlier overflow. Unlike the ordinary wrapping sum, these compare ranges before calculating the addition. The caller owns each returned record.

## Fair local token measurements

The [fixed benchmark](../benchmarks/stdlib-v02/compare.py) adopts these APIs on the three existing cross-language workloads without changing fixed contracts: sorted search, rolling sensor mean, two-consumer air report/calibration. It includes the previous task text, region/file metadata and all application source and manifest declarations. It also tests the same capped shared-library edit. No original benchmark files or prior-language source implementations were modified.

We record four relevant context conditions:
1. Warm application/raw source counts include the actual package pin/import declarations. Warm whole packets include the same task/contract/region labels. Each language's standard library is assumed available. Other languages' existing builtin calls and imports are not removed.
2. Warm whole with syntax and std API cards charges extra information needed by a model unfamiliar with Niral; both detailed and concise cards are retained.
3. Checkout whole adds the actual exact lock(s), even when two projects pin the same standard package. Other-language comparison fixtures contain no separately vendored local dependency lock.
4. Vendor audit adds **all** std 0.2.0 manifests, descriptors and library source bodies (not just favorable selected functions) to the checkout packet. This is not directly comparable to another language's warm packet; its runtime/standard-library source would also need to be provided for a full audit.

For the fixed three, using o200k_base (previous named → new library-based):
    
| Fixture | Raw Niral code only | App source incl. manifests/pins | Warm whole context | Whole + concise syntax/API |
|---|---:|---:|---:|---:|
| Search | 168 → 101 | 168 → 142 | 353 → 339 | 456 → 486 |
| Signal | 275 → 207 | 275 → 248 | 500 → 479 | 603 → 642 |
| Air | 181 → 209 | 361 → 388 | 714 → 745 | 817 → 863 |
| **Total** | **624 → 517** | **804 → 778** | **1,567 → 1,563** | **1,876 → 1,991** |

So the actual authored Niral code is 17.1% smaller (28.3% below the original numeric code's 721 tokens); app source plus configuration is 3.2% smaller. This does **not** yield a universal input-context advantage: warm whole is nearly unchanged, the concise sufficient-card total is 6.1% higher, and the detailed-card total is 2,154. Charging exact locks raises the detailed-card total to 4,279 and auditing the full vendor source raises it to 13,699. Previous warm whole context for Rust is 1,398 and Python is 1,134. Search alone beats Rust's 349 warm whole tokens, but remains above Python's 294, and its Niral-card total still costs more. The result identifies dependency/tooling context overhead as a real remaining constraint, not evidence that Niral uses fewer tokens than Rust or Python overall.

The resulting [receipt](../benchmarks/stdlib-v02/verification.json) retains the same public local tiktoken encodings, all packet hashes and both earlier baselines. Neither encoding is Claude's measured tokens, an AI success-rate comparison, billed usage, or a runtime speed comparison. The standalone rolling calculation remains application code; it is not disguised as a special standard-library shortcut. The independent sequence application checks reuse outside the fixed workload.

The runtime checks execute 900 fixed search results, 784 rolling-sensor results, 64 air-project results and 64 capped-edit results against independent Python oracles. Source and packed executables produce exact same outputs and hashes. An extra independent native suite checks 291 array outputs (all three element types, empty/reversed/extreme range bounds, fill, copies, reductions) and 238 checked arithmetic results against Python integers. The prior verifier repeats historical native/packed, multithreaded images, independently validated shaders and bit-for-bit stage1 bootstrap controls.

```sh
python3 -m unittest discover -s tests -p test_stdlib_v02.py -v
python3 benchmarks/stdlib-v02/compare.py --baseline /path/to/5b16355 --output /tmp/stdlib02.json
```

The native stage1 compiler still lacks source imports and these aggregate types. Use the reference frontend for this library. The existing module linker, exact package format and old version continue to work.
