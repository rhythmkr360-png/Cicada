# Find, scan and filter

Three general contextual source forms for searching and transforming arrays.
They lower to existing typed loops, comparisons, array operations and releases;
no new runtime opcode or library is needed.

```text
:names
using data:=I(6);
data[0]=4;data[1]=-1;data[2]=8;data[3]=2;data[4]=-5;data[5]=3;
first:=find j in l(data):data[j]<0;
using good:I=filter j in l(data):data[j]>=0:data[j];
using totals:I=scan acc=0,j in l(good):acc+good[j];
!first,l(good);
for j in l(totals){!good[j],totals[j];}
```

Run `python3 cicada.py run examples/array-pipeline.cicada --ownership checked`.
The first negative value is at index 1; the accepted values are 4, 8, 2, 3;
the corresponding running totals are 4, 12, 14, 17. The original data is unchanged.

| Form | Exact result |
|---|---|
| `find j in [lo,]hi:P` | First absolute integer index where boolean P holds, or -1 on miss/empty. |
| `scan acc=seed,j in n:E` | Fresh typed array of n ordered post-step accumulator values. No initial seed element. |
| `filter j in n:P:E` | Fresh typed array of accepted element values, in ascending index order. Exact length. |

## Evaluation and bounds

**Find** accepts a typed `i` or inferred result. Lower and upper integer bounds are evaluated once in that order; omitted lower bound is zero. A reversed or empty half-open range evaluates no predicates and returns -1. It evaluates the boolean predicate only once per visited index, stopping at the first match even if that index is -1. On ranges including -1, this sentinel can also be a real matching index; use a nonnegative index range if you need the result to distinguish hit and miss.

**Scan** requires a typed `I`, `D` or `B` result; generic `a` also works. The corresponding accumulator has type `i`, `d`, `b` or generic `t`. Seed and integer count are evaluated once, seed first, and the seed and expression must exactly match the element type. Each ascending j in [0,n) updates the scalar accumulator once, then stores it at that position. A zero count yields a fresh empty array and does not evaluate E. A negative or unsupported allocation size traps after evaluating seed and count, before the first step. Ordinary integer wrap and double evaluation order are unchanged.

**Filter** requires the same typed array result types as scan. Its integer count is evaluated once. For every ascending j in [0,n), it evaluates the boolean predicate P exactly once; if true, it then evaluates E once and appends that value. P may have ordinary side effects, so a later E sees any earlier mutation. No predicate recheck or second source pass occurs. A zero count allocates an empty result with no predicate calls; a negative or unsupported count traps before any predicate. The return length is the actual accepted count, not the input capacity. Output is stable, including duplicates.

Filter saves code, not necessarily memory or execution time. It allocates a private scratch array at input capacity n, saves the accepted values once, then allocates the exact output and copies those selected values. Scratch is explicitly released before returning the new owner. Peak element storage for these two arrays is n + accepted-count, plus normal runtime allocation overhead; scratch and result are not a view into the original input. If a program traps, normal process termination applies. Do not assume a large sparse filter is memory-cheap.

These are RHS forms (typed local, return, or function expression body), not arbitrary nested expressions. Index/accumulator names are scoped to the term(s), not available in the seed, bounds or following code. The words `find`, `scan` and `filter` are still ordinary variable and alias names outside the documented syntactic shapes. Ordinary type/ownership checks apply, including to called functions and captured arrays. The existing checked `using` mechanism handles the returned owner; manual mode requires the caller to manage it. No stage-1 subset syntax change.

See also [sort, reverse, unique and zip](array-transforms.md) for ordered copies, deduplication and pairing.

## Verification

The [matched report pipelines](../benchmarks/array-queries/verify.py) compare explicit Cicada, Cicada queries, Python and Rust. Both tasks apply a real unique-fragment change through the snapshot-bound Cicada CLI patch and verify every output on deterministic arrays, including empty, duplicate, positive and negative values. The recorded source and compiled-context token counts are public-tokenizer measurements of exact text, not measured billed model usage or runtime speed.

Measured o200k_base tokens (source only):

| Report | Explicit Cicada | New forms | Python | Rust |
|---|---:|---:|---:|---:|
| Ledger filter and running balance | 151 | 90 | 87 | 127 |
| Latched alerts and positions | 155 | 95 | 88 | 125 |

The complete plain prompt plus reference edit is 202 → 141 for the ledger and 212 → 152 for alerts. Python's corresponding plain totals are 137 and 142, Rust's 177 and 179. A plain prompt does not include a language grammar card. Using the actual Cicada whole-context card plus the real successful edit, the totals instead rise from **413 → 425** and **423 → 436**: new syntax needs explanation and the two short examples are not large enough to offset those additional tokens. No claim of universal token savings follows.

All four variants match the ledger oracle on 1,656 outputs before the edit and 1,420 after; alert variants match 2,612 and 2,643 outputs respectively. Both use 50 arrays, including unchanged-input checks, and all four Cicada native optimization levels match their packed counterparts. See the [receipt](../benchmarks/array-queries/verification.json) for both tokenizers, full context modes and exact source/output hashes.

```sh
python3 -m unittest discover -s tests -p test_array_queries.py
python3 benchmarks/array-queries/verify.py --output /tmp/array-queries.json
```
