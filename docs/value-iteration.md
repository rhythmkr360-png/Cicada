# Array value and window iteration

Cicada supports direct ordered traversal of a named scalar array, including
a bounded window, rather than repeatedly spelling its length and element
access. Star Thought lowers these forms to ordinary typed length, element
reads, loops, comparisons and arithmetic.

```text
using data:I=map j in 6:j*2-4;
total:i=sum of data;
best:=top of data[1:5];
for j,x of data[1:5]:!j,x;
weighted:i=sum j,x of data:x*j;
!total,best,weighted;
```

Run `python3 cicada.py run examples/value-iteration.cicada --ownership checked`.
The original array is -4, -2, 0, 2, 4, 6. The window reports absolute
index/value pairs (1, -2), (2, 0), (3, 2), (4, 4); total is 6, best
absolute index is 4 and weighted sum is 50.

## Ranges and forms

- Use `of A` for the full array, or `of A[lo:hi]` for an explicit ascending
  half-open iteration window. A is a named scalar array, not a record or
  temporary array expression. Length is read once in the full form; the
  explicit integer bounds are evaluated once left to right, outside the
  iterator bindings. There is **no materialized slice, clipping, or
  negative-index wrapping**. A visited invalid element index traps by the
  same checked array operation as a handwritten range; empty/reversed
  bounds perform no element read. Indices are always absolute in A.
- `for x of A{body}` or `for j,x of A[lo:hi]{body}` binds the scalar element
  and optional absolute index once per visit. The single-statement colon
  body is also supported. Index and value bindings are read-only. The
  source variable cannot be rebound during the body; ordinary element
  writes and calls use the existing ownership and borrow checks, and
  following iterations observe previous writes. The source is not moved,
  cloned or implicitly released. An early return or lexical owner
  cleanup is handled as in an indexed loop.
- `sum of A`, `top of A[lo:hi]`, and `bottom of A[lo:hi]` use actual
  elements directly as terms or scores. Sums have the existing explicitly
  typed numeric result and ordered zero seed. Top and bottom return the
  first absolute index of the greatest/least numeric score, not its
  value, or -1 for an empty range; strict comparisons retain the same
  ties, signed zeros and NaN ordering as the existing extrema forms.
- Add a projection with `sum j,x of A:E`, `top x of A:E`, or
  `bottom j,x of A:E`. Similarly, `count x of A:P`, `find j,x of A:P`,
  `any x of A:P` and `all x of A:P` use boolean predicates. Find returns
  the first matching absolute index; find/any/all stop before reading the
  next element after a decisive result. Count visits every element.
  `fold acc=seed,j,x of A:E` evaluates the scalar seed before the bounds.
  Existing empty results and numeric/boolean typing rules are unchanged.
- The allocating forms `map j,x of A:E` (including
  `map j,x of A{...;yield E;}`), `scan acc=seed,x of A:E` and
  `filter j,x of A:P:E` use whole-array traversal only. They return the
  same explicitly typed fresh arrays, post-step accumulators, or stable
  exact-length selections as the original forms. Allocate a window
  explicitly with an ordinary count-based map if a new array of a
  window is needed. Filter evaluates its predicate on the visited
  snapshot, then E on the same snapshot if selected, even if a predicate
  call changed the input. The existing scratch memory rule is unchanged.

In a projection or loop body, x is a scalar value captured before its
term/body executes. A later call or input write may change the source
but does not change that already-read value. Even a projection that does
not refer to x reads a visited element; it cannot silently remove its
bounds check. Named scoped map bodies cannot rebind the input and retain
their final yield and local-ownership semantics. Ordinary direct-index
forms, type annotations, aliases, ABI, source formats and packed programs
remain valid. If the source has the potentially ambiguous name `in`,
use the explicit projected form (e.g. `sum x of in:x`), retaining the
existing valid range grammar `sum of in n:of`.

## Native lowering and exact behavior

A direct identity reducer packs byte-for-byte as its ordinary indexed
range counterpart. When a projected value is used exactly once, at the
first eagerly evaluated position of its ordinary expression, the
compiler substitutes the original element access and avoids a needless
temporary. Moving that same read later (after a call or other operand)
or duplicating an access is not permitted. All other projections use a
once-per-index scalar snapshot. Both `for j,x of A` and map blocks with
element bindings lower identically to the corresponding explicit indexed
loop/block with a first cached scalar declaration. Thus existing native
optimization passes remain available and repeated source accesses can
be avoided without a new opcode or weaker check.

For example, a luminance classification may test the same pixel several
times, add its sum and square, and create a per-pixel classification mask.
Value iteration expresses one checked read and reuses it. It should not
be compared as an optimization over explicit source that already caches
the same value: the two native code images are identical.

## Measurements

The [reproducible benchmark](../benchmarks/value-iteration/verify.py)
keeps all 17 meter report fields per meter, the exact demand thresholds
750 and 700, and the same iteration algorithms. It measures both public
tokenizers, actual full/compact known-target context, cold retrieval
(including catalog selection when needed), and the new guarded
literal-only edit mode. Raw whole-program and known-target payload counts
are separate quantities.

The independent image workload uses the original NASA Blue Marble
1024×574 JPEG fixture, converts its pixels to integer luminance and
calculates shadow/midtone/highlight classes, useful-exposure count,
luminance sum and squared sum. The checked report is separately exercised
on 50 vectors including empty arrays and boundary values. The full image
mask has an independent exact byte oracle across every pixel and both
boundary values; manual runtime I/O in the timing driver is outside the
checked report. Indexed repeated reads, explicit cached-value loops and
the new value form are measured separately. The latter two have identical
packed/native images. No model inference, billing or general Rust
performance claim follows from these measurements.

### Whole source versus model payload

These are the actual o200k_base whole program source counts, known-target
model prompt + exact edit reply, and the best sufficient cold prompt
strategy (including catalog discovery if cheaper). The cl100k_base raw
counts are also included:

| Meter variant | Raw o200k / cl100k | Compact whole + edit | Literal target + edit | Cold best |
|---|---:|---:|---:|---:|
| Previous compact readable | 682 / 674 | 1,113 | 542 | 674 |
| Identity and projected reducers only | 667 / 660 | 1,136 | 571 | 703 |
| Explicit cached-value loop | 683 / 678 | 1,114 | 542 | 674 |
| New value iteration | 659 / 656 | 1,136 | 571 | 703 |
| Previous formatting-only | 648 / 640 | 1,079 | 539 | 671 |
| New formatting-only | 625 / 621 | 1,102 | 568 | 700 |

The readable whole source shrank by 23 tokens (3.4%). The optional
formatting controls preserve every lexer token and compiled artifact;
625 is not a syntax-only count or a model comprehension measurement.
Neither whole-program variant has reached the 500-token target. The
compact guide shares the existing range/bounds explanation and only
adds semantics for array-window, identity, projection, body and allocation
forms actually present. Nevertheless, its extra guidance increases the
meter's known-target literal payload by 29 tokens and its whole compact
payload by 23. No complete model-context token win is claimed. The prior
parent compiler's actual full and compact model messages on unchanged
source and task are byte-identical to the current compiler's. The guarded
literal-only edits are real successful CLI patches and retain source
provenance; they are not whole-program rewrites.

The independent report source is 136 / 134 tokens with repeated indexing,
134 / 132 with an explicitly cached scalar, and 128 / 126 with value
iteration. The corresponding compact whole+edit counts are 393, 391 and
403; the literal-target counts are 445, 443 and 455. The additional
guide costs also exceed the raw savings on this small report. Each
version matches 2,272 checked report values at each boundary across
50 vectors, plus every one of the 587,776 actual image mask pixels.
Every meter variant matches all 2,176 outputs at both thresholds.

### Native timing

Sixty interleaved fresh-process -O3 executions per pinned CPU and
variant, including process startup/input/allocation/compute/output,
excluding compilation:

| Workload | CPU 5 median ms | CPU 8 median ms |
|---|---:|---:|
| Meter previous | 4.297 | 4.472 |
| Meter explicit cached | 4.269 | 4.469 |
| Meter new value iteration | 4.301 | 4.471 |
| Photo repeated indexed reads | 10.066 | 10.776 |
| Photo explicit cached read | 7.332 | 7.787 |
| Photo value iteration | 7.289 | 7.984 |

The meter paired previous/new medians were 1.006× and 0.991×
(31/60 and 29/60 faster), effectively neutral. The image's original
report has six input-element read sites in its typed AST (some conditional),
the explicit cached and value-loop versions each have one. Pairing new
versus repeated indexing gives 1.382× and 1.358×, with 59/60 and 60/60
faster runs. This is about 26–28% less elapsed than repeated reads on the
measured image workload, not a faster backend than the already-cached
explicit source: those two have identical machine-code bytes at all
optimization levels. All 720 timed stdout reports match; the optional
image export is omitted from timing only, with all pixels byte-verified
separately. See the [exact receipt](../benchmarks/value-iteration/verification.json)
for raw timings, quartiles, input/read-site counts, model prompt hashes,
both tokenizer encodings and packed/native/image oracle evidence.

The final frozen compiler and guide passed all 564 regression tests with
Vulkan validation (no skips), plus the preceding eight focused iteration
checks and twenty-five focused context/guide checks. All 46 historical
packed/native pairs, 16 eight-worker images, two validated GPU shaders
and the native stage-1 bootstrap remain byte-identical. Star Thought is
the compiler name; the Cicada language name, old command/version output,
source filenames and packed ABI are unchanged.



```sh
python3 -m unittest discover -s tests -p test_value_iteration.py
python3 benchmarks/value-iteration/verify.py --baseline PINNED_PARENT \
  --photo blue-marble.jpg --output /tmp/value-iteration.json
# After other tests finish, on permitted CPU IDs:
python3 benchmarks/value-iteration/verify.py --timing-only \
  --photo blue-marble.jpg --output /tmp/value-iteration.json --cpus 5 8 --rounds 60
```
