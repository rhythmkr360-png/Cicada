# Sort, reverse, unique and zip

These contextual forms transform existing named scalar arrays into fresh,
independently owned arrays. They are ordinary typed frontend lowerings, not
new runtime, packed-format, foreign-library or stage-1 instructions.

| Form | Result and cost |
|---|---|
| `sort of A` | Stable ascending numerical copy, O(n log n) comparisons and time, O(n) additional scratch. |
| `reverse of A` | Reversed copy of the scalar array, O(n) time and one result buffer. |
| `unique of A` | **Sorted** distinct numerical values, O(n log n) time, exact result length. Not a first-occurrence-ordered set. |
| `zip x,y in A,B:E` | One typed result for each ascending pair of scalar values, length min(l(A),l(B)), O(n) evaluations with n that smaller length. |

For example:

```text
:names
using data:=I(6);
data[0]=4;data[1]=-1;data[2]=8;data[3]=4;data[4]=-1;data[5]=3;
using ordered:I=sort of data;
using distinct:I=unique of data;
using descending:I=reverse of distinct;
using paired:I=zip x,y in ordered,descending:x+y;
for j in l(ordered){!ordered[j];}
for j in l(distinct){!descending[j],paired[j];}
```

Run `python3 cicada.py run examples/sort-zip.cicada --ownership checked`.
The sorted values are -1, -1, 3, 4, 4, 8; the distinct descending values
are 8, 4, 3, -1. Pair sums are 7, 3, 6, 3. The original input is unchanged.

## Types, order, bounds and memory

- Sort and unique require a typed integer `I` or binary64 `D` result array.
  Generic `a` is supported for numeric specializations; boolean sorting is
  deliberately not supplied. Source and result element types must match
  exactly. The stable bottom-up mergesort uses iterative adjacent-run merges.
  Equal values retain their original relative order. Negative and positive
  infinity follow normal ordered comparison; **all NaNs sort after ordered
  values**, in their original relative order. Signed zeros compare equal and
  keep their original order. No score is recomputed, no floating arithmetic
  occurs, and stored values are copied unchanged.
- Unique sorts privately then compacts adjacent equal values in place, retaining
  the first among equal values, including the original first signed zero. All
  NaNs are considered one distinct class, retaining the first NaN. This is a
  deliberately different rule from ordinary floating equality. A final
  exact-length array is copied from the retained prefix.
- Sort copies the source before merging. For length greater than one it uses
  two fresh n-element buffers (the current result and scratch), swapping
  private owners at each level; scratch is released before the result
  escapes. Unique also releases that scratch before it allocates its final
  array. Peak new storage is at most two n-element buffers, plus ordinary
  allocator/stack overhead, and the caller's original source is additional.
  A zero-length input produces a fresh empty owner; no element is read.
  Bounds in the merge are formed from existing length and remaining
  capacity, so index arithmetic cannot overflow.
- Reverse accepts `I`, `D`, `B` or generic `a`, same as its exact source
  array type. It reads from the last input element down to the first and
  writes into a separate correctly-sized array, with no scratch.
- Zip accepts two named arrays of arbitrary scalar element types and a typed
  `I`, `D`, `B` or generic `a` result. It evaluates the two lengths once,
  left then right, and stops at the smaller length. Each left/right element
  is read once, left first, bound to local scalar values x and y; E is
  evaluated once on those values and stored. Old array owners are not moved,
  aliased or consumed. Ordinary side effects in E (including permitted
  writes to captured source arrays) retain their sequence; later iterations
  read the resulting input contents. A zero-length result never reads an
  element or evaluates E. Passing the same source twice is legal since
  these are scalar reads. E may use explicit casts for mixed input types.

All operations use ordinary typed allocations and accesses. Invalid sources
or element types fail type checking, and allocation failures trap normally.
They occupy a typed local RHS, typed return, or function expression body,
not arbitrary expression operands. Names of the zip elements are scoped
only to E. Contextual recognition preserves existing variables and function
aliases named sort, reverse, unique and zip. Each successful operation
returns an owned array; checked `using`, direct return and manual release
work exactly as with map. No existing library, package pin, wire type or
legacy source grammar was replaced.

## Measurements

The independent [ranking and catalog benchmark](../benchmarks/array-transforms/verify.py)
checks every output on fifty arrays per report, including all original
input values, both before and after a real snapshot-bound unique-fragment
edit. The baseline explicit Cicada algorithms and the new forms both
perform stable iterative mergesort; Python and Rust use standard library
sort/dedup and have different algorithms. The receipt separates raw
source, plain complete prompts plus reference edit, and actual
compiler-provided model context plus edit. These are tokenizer counts,
not observed model usage, comprehension or billing.

With the existing full used-form grammar card, the o200k_base measurements
are:

| Report | Raw explicit → query Cicada | Complete whole-context + edit | Raw Python | Raw Rust |
|---|---:|---:|---:|---:|
| Ranking and mirrored gaps | 295 → 85 | 580 → 386 | 65 | 101 |
| Sorted unique catalog | 371 → 93 | 695 → 409 | 61 | 89 |

The plain complete prompt + edit comparison is 346 → 136 for ranking
(Python 115, Rust 151) and 421 → 143 for the catalog (Python 110, Rust 138).
Cicada's full compiler context is valuable semantic guidance, not the
same prompt envelope as the plain language comparison. New forms
substantially reduce both the authored source and actual compiler context
relative to explicit Cicada; Python remains smaller on these examples.

Every language matches all 3,926 ranking outputs on each version and
2,297 / 2,281 catalog outputs before / after. Cicada native and packed
artifacts match at O0, O2, O3, Os. See the [exact
receipt](../benchmarks/array-transforms/verification.json).

A separate process-level workload generates 32,768 integers using the same
deterministic generator, sorts, and computes an independent-oracle checked
checksum. Across 24 randomized interleaved rounds on each pinned CPU,
median milliseconds were:

| CPU | Explicit Cicada | Sort form | Python | Rust |
|---|---:|---:|---:|---:|
| 5 | 6.001 | 5.981 | 26.779 | 2.941 |
| 8 | 5.932 | 6.214 | 26.733 | 2.882 |

This includes startup, generation, allocation, sort, checksum and output.
Both Cicada programs use the same stable bottom-up mergesort; the small
mixed differences do **not** establish a speedup. Python and Rust use
their own standard library stable sorting algorithms and different
runtimes, so this is an end-to-end comparison, not a ranking of native
compiler code generation. All 192 measured executions matched the
expected checksum. The receipt preserves every timing sample.



```sh
python3 -m unittest discover -s tests -p test_array_transforms.py
python3 benchmarks/array-transforms/verify.py --output /tmp/transforms.json
# Optional full-process sort timings, when the machine is otherwise quiet:
python3 benchmarks/array-transforms/verify.py --timing-only \
  --output /tmp/transforms.json --cpus 5 8 --rounds 16
```
