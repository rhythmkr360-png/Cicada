# Ordered iteration in readable Niral

Use a typed result instead of manually allocating an array, maintaining an index, and returning the buffer. For example, this entire checked program doubles three inputs, then sums the outputs in order:

```text
:names
@1:double(v:I)I=map j in l(v):v[j]*2
@2:sum(v:I)i=fold total=0,j in l(v):total+v[j]
@0()i{
 v:I=map j in 3:j+1;
 w:=double(v);!sum(w);
 f(w);f(v);^0;
}
```

Save as `double.nr` and run `python3 niral.py run double.nr --ownership checked`. It prints `12`. These are contextual forms in `:names` source, not new VM instructions, a higher-order callback system, a parallel scheduling directive or a neural operation. Prior aliases named `map`, `fold` or `for` still work.

| Form | Behavior |
|---|---|
| `map j in n:E` | Evaluate integer count once, allocate a **fresh** array of the result type, then evaluate and store E at each ascending integer j in [0,n). Empty map returns an owned zero-length array. Negative/oversized counts trap at allocation, before E runs. |
| `fold acc=seed,j in lo,hi:E` | Evaluate seed, start and stop **once, left to right**. Walk increasing integers in [lo,hi); each iteration evaluates E with the previous acc and replaces acc. Return the seed unchanged when empty. Write `j in hi` for a zero start. |
| `for j in lo,hi{body}` | Same integer half-open range, without a result array. The scoped index is read-only. Bounds may be negative; hi ≤ lo is empty. A direct return exits the enclosing function. |

**Where allowed:** `map` and `fold` occupy a function's expression body, a return (`^map ...;`), or the RHS of an *explicitly typed* new local declaration (`scores:D=map ...;`, `count:i=fold ...;`). Not available in arbitrary nested expressions, compound assignments or bare `:=` initializers. Factor a named helper to compose them. The compiler needs a declared array type for map and a scalar type for fold; existing element, integer-bound and accumulator checks still apply. Generic scalar/array result types `t/a` specialize normally.

**Scope and order:** Seed/bounds are evaluated outside the scope of the iteration names. The bindings exist only in the body and may not shadow live names. Captured values and ordinary function calls are permitted; side effects are sequenced. Map does not promise purity or automatic parallelism. Fold does not reassociate floating sums. Normal integer wrap rules still apply to *user expressions*; the generated step itself cannot overflow because it runs only below a representable exclusive upper bound.

**Ownership and compatibility:** Map introduces one result array, no implicit scratch array or callee ownership transfer. Fold/for allocate only scalar locals. In checked mode an owned result must move, return or release; reads and writes retain bounds, alias and borrow protections. Manual mode remains manual. The Python-hosted reference parser lowers the forms to concrete NRL1 declarations, checked array operations and while blocks before the existing type checker and backend. The stage-1 subset parser does **not** learn this source grammar. Source and packed input compile to byte-identical executables for each tested program; this does not imply new snippets produce the same instruction bytes as every possible handwritten loop.

The [ordered reductions extension](ordered-reductions.md) adds zero-seeded numeric sums, first-tie `bottom`/`top`, direct nested scalar sums and compact scalar declaration/print lists without introducing new wire opcodes. [Rolling windows, comparison chains and scalar min/max](rolling-windows.md) add opt-in convenience forms. [Find, scan and filter](array-queries.md) add first-match search, per-step accumulations and stable filtering into fresh owned arrays.

See [compact signatures, scoped bodies and block maps](compact-bodies.md) for optional integer signature defaults, one-statement control bodies and statement-based map elements.

See [array value and window iteration](value-iteration.md) for named-array projections and identity reductions without materialized slices.

## Measurement

The [receipt](../benchmarks/declarative-iteration/verification.json) and [driver](../benchmarks/declarative-iteration/measure.py) compare application source, complete model-facing inputs (with grammar, ownership and called API contracts), and the actual replacement declaration for a **scripted**, oracle-checked edit. No paid model was invoked; these are not measured tokens per successful AI edit. Existing fixed tasks, focus IDs, hidden inputs and public APIs are unchanged. Search has no appropriate new iteration in its already-compact pinned standard-library wrapper and is intentionally unchanged.

o200k_base results (old handwritten Niral → new source):

| Workload | Authored application tokens | Complete whole input tokens | Reference edit output tokens |
|---|---:|---:|---:|
| Three fixed comparisons combined | 517 → 494 | 1,776 → 1,819 | No new combined output metric |
| Separate calibration / weighted sum | 91 → 59 | 287 → 305 | 49 → 28 |
| Seven-function integer classifier | 360 → 284 | 541 → 529 | 48 → 44 |

The three fixed focused inputs also **grow**, 1,671 → 1,714. The small programs save 23 source tokens (4.4%), but their new syntax explanations cost more than that. The classifier saves 76 source tokens (21.1%); its complete input plus scripted replacement falls from 589 to 573 (2.7%). For the small calibration edit, summing the complete input and output separately gives 336 → 333; counting one concatenated transcript with a replacement marker gives 338 → 335. Do not conflate either with observed model usage.

On the fixed identical *plain* envelope (no Niral-specific card, all listed as whole), Python is 960, JavaScript 1,122, Go 1,199, Rust 1,221, new Niral 1,309, C++ 1,429 and C 1,720. On just the independent calibration replacement, Python/JS/Niral/Rust are 23/25/28/44. Niral is **not lowest overall**. Two tokenizers, full per-case counts, prior prompt hashes and limits are in the receipt.

The original three tasks still match 900 search outputs, 784 signal outputs and 64 outputs for each of the two versions of the shared-project edit. The independent calibration task matches 520 outputs per version in native Niral, Python, Rust and JavaScript. The classifier matches 405 integer outputs per version across 24 input sets, including five changed tie outcomes. Source/packed executables match and 46 historical CPU/packed artifacts, 16 additional eight-worker images, two validated SPIR-V modules and the native stage-1 image are unchanged.

The separate bounded-integer classifier covers per-feature calibration, dense rows and activation, residual addition, and choosing a winner. Both spellings expose the same seven functions, use the same number of buffers and do the same work. A checked CLI patch changes how ties are broken. Its independent Python oracle checks intermediate layers, output, input preservation and both pre-/post-edit predictions, not just a handful of returned labels. This is not evidence about model quality, training speed or GPU inference.

Reproduce on Linux x86-64 using the repository test dependencies, Rust, Node and tiktoken 0.12.0 (o200k_base and cl100k_base). Optional `--baseline` takes an untouched checkout of the pinned parent for historical native, SPIR-V and bootstrap checks.

```sh
python3 -m unittest discover -s tests -p test_declarative.py
python3 benchmarks/declarative-iteration/measure.py --baseline ../parent --output /tmp/iteration.json
```

For a single traversal that collects several seeded maxima/minima, running counts, sums and run-length statistics, use ordinary accumulators and the [fused update statements](aggregate-updates.md).

For neighboring scalar values, complete blocks and single-quotient integer division, see [stream windows and divmod](stream-windows.md).
