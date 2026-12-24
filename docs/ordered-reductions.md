# Ordered sums and indexed extrema

These readable source forms lower to ordinary checked integer-index loops, not a new runtime operation, callback, vector instruction, or application-specific library. They complement the original [map, fold and counted loop forms](declarative-iteration.md).

```text
using data:I=map j in 5:j*j;
total:i=sum j in l(data):data[j];
best:=top j in l(data):data[j];
!total,best;
```

Save as a script and run `python3 cicada.py run example.nr --ownership checked`. It prints `30` and `4` on separate lines.

## Exact semantics

- `sum j in hi:E` and `sum j in lo,hi:E`: evaluate the integer bounds once, left to right. Iterate upward over the half-open range, with default lower bound zero. Each term is evaluated **exactly once**, added in index order from the typed zero seed. Use an explicitly typed `i` or `d` declaration/return (generic `t` specializes to a numeric type). Empty or reversed bounds give zero; integer addition wraps as ordinary Cicada arithmetic; double uses the same ordered binary64 addition as `fold acc=0.0,...:acc+E`, including cancellation, signed zero, infinity and NaN behavior. No permission to reassociate floating reductions is added.
- `bottom j in lo,hi:E` and `top j in lo,hi:E`: return the integer **index**, not the score. The result type is always `i`; `best:=top ...` can infer it. Scores must be consistently `i` or `d` and each index's score is evaluated once. The first score is evaluated only if the range is nonempty. Subsequent candidates use strict `<` or `>`: ties retain the first index and unordered floating comparisons do not replace the current best (a NaN first score therefore stays, a later NaN does not win). No artificial initial numeric score is used. Empty/reversed bounds return `-1` without evaluating the score. **If negative indices are allowed, `-1` may also be a valid winning index**; guard empty bounds yourself before using the result as an array index.
- A `sum` may appear directly as the entire typed element expression of a `map` or term of another `sum` or `fold`. The inner bounds and term are evaluated at that outer iteration, not lifted outside it. This is not arbitrary nested expression/control-flow lifting: an expression such as `1+sum ...` still requires a separate typed declaration.

For example, calculate the total of each three-cell row:

```text
using rows:I=map row in 2:sum j in row*3,(row+1)*3:j;
!rows[0],rows[1];
```

It prints 3 and 12. As before, `using` is a checked lexical owner and its release is generated at scope exit.

## Compact scalar declarations and output

```text
count,total,longest:=0;
count+=1;
!count,total,longest;
```

A grouped declaration with no type accepts a scalar literal (integer, double, boolean, or signed numeric literal). For an arbitrary scalar expression, use an explicit scalar type, e.g. `a,b:i=helper(7);`. Evaluate the initializer exactly once and copy its scalar value to each fresh name. Names enter scope only after the initializer is parsed; shadowing/duplicates fail as before. Array/record references are not permitted, so this cannot introduce ownership aliases.

A named `!a,b,c;` statement means three ordinary print statements, in order. Each expression is evaluated and printed before evaluating the next one; each value still occupies its own line. It does not create a list, change the output format, or cause all expressions to evaluate before printing. The old single-expression print and individual declarations remain unchanged. The spellings are contextual and do not reserve existing local names/function aliases named `sum`, `bottom` or `top`.

## Filter and limit values

| Form | Result | Empty or reversed range |
|---|---|---|
| `count j in [lo,]hi:P` | Integer count of true predicates, using ordinary wrap64 addition. Visits every index. | `0` |
| `any j in [lo,]hi:P` | Boolean. Stops immediately after the first true predicate. | `F` |
| `all j in [lo,]hi:P` | Boolean. Stops immediately after the first false predicate. | `T` |
| [`find j in [lo,]hi:P`](array-queries.md) | Integer first matching absolute index. Stops immediately after the first true predicate. | `-1` |

As with `top` and `bottom`, integer bounds are evaluated once, left to right. Each visited predicate runs once, in ascending index order; no later read, call, or trap occurs after a decisive result. Use a typed or inferred local, a return, or a function expression body. These forms produce scalar results and allocate no arrays. The words remain usable as ordinary names outside these shapes.

`clamp of x,lo,hi` returns a **value**, not an index. It evaluates all three arguments once, left to right, and requires matching integer or double types. First replace the value with `lo` if it is smaller, then replace it with `hi` if it is larger. This is the value of doing `max of x,lo` followed by `min of result,hi` with strict comparisons. For non-NaN arguments with reversed limits the result is `hi`. A NaN input passes through; a NaN limit does not constrain its side. On equal comparisons, including opposite signed zeros, the current value is retained.

Try the complete [readings example](../examples/readings.cicada): it finds the indices of the highest and lowest reading, counts warm readings, stops early on alerts, and limits a display value.

A [matched source-token check](../benchmarks/scalar-queries/verification.json) compares four small readings helpers written explicitly versus with the new forms: 113 → 77 raw o200k tokens, 111 → 75 cl100k, with all 522 outputs identical across 47 inputs. Changing only the two extrema words in the existing meter report saves **two** raw tokens (707 → 705 o200k, 699 → 697 cl100k); packed bytes and native builds are identical. These are source counts, not model billing or evidence of a runtime speedup. [Reproduce the comparison](../benchmarks/scalar-queries/verify.py).

## Historical meter audit and practical comparison

| Version | Raw source, o200k | Raw source, cl100k | Complete matched edit, o200k |
|---|---:|---:|---:|
| Previous Niral | 865 | 844 | 1,093 |
| Reduced Niral | 758 | 750 | 1,092 |
| Matched Python | 807 | 804 | 852 |
| Matched Rust | 1,089 | 1,084 | 1,134 |

The source is 107 o200k tokens smaller (12.4%) without dropping any report logic. It is below the matched Python source but still exceeds Python's complete context, and has not reached 500 tokens. The full grammar legend offsets nearly all raw meter savings. The actual snapshot-bound whole/focused context plus scripted edit is 1,126→1,109, excluding the separately counted host selector. The independent row-inventory report has raw o200k counts of 242→163 (32.6% lower), versus Python 124 and Rust 197; its actual whole context plus reply is 508→519 (legend overhead outweighs savings). All 22 row fixtures match all 519 output values per language.

Every meter version matches the original oracle on all 2,176 report values at both thresholds. A fresh-process Niral-only comparison (-O3, 24 interleaved baseline/reduced pairs per CPU, identical full output) measured median 4.293→4.095 ms on CPU 5 (18/24 faster, paired median 1.076×), 4.445→4.277 ms on CPU 8 (15/24 faster, paired median 1.033×). These timings include process startup, allocation, I/O and formatting, not compilation. They suggest no clear regression and modest improvement on this workload, not a general performance claim. Rust and Python were not timed in this run.

499 regression tests passed; 46 historical native/packed pairs and 16 additional eight-worker images are byte-identical, with validated integer/float SPIR-V and native bootstrap controls.

The [reproducible benchmark](../benchmarks/ordered-reductions/measure.py) includes the exact previously matched fused Niral/Python/Rust meter sources and prior receipt, plus the reduced Niral source and unchanged independent oracle. Every version retains the same 128 meters, 14 days, 96 intervals per day, all 17 output fields and both 750/700 demand-threshold cases. The demand and trend loops remain fused single scans. Indexed extrema visit the same two shift-search ranges (caching each pure indexed score instead of re-reading the winning sample), and nested daily sums retain the same array allocation and row traversal. No threshold assumption, output field, tariff or model input was removed. The separate row-inventory fixture covers empty, equal, negative and random rows; it checks the full report and unchanged input.

The actual complete task prompt includes the grammar legend and exact scripted successful old/new fragment; snapshot-bound model context is also recorded separately. Public tokenizer counts are not actual model inference or usage; no model was called.

```sh
python3 -m unittest discover -s tests -p test_reductions.py
python3 benchmarks/ordered-reductions/measure.py --baseline PINNED_PARENT --output /tmp/reductions.json
# Optional matched Niral-only timing on permitted CPU IDs:
python3 benchmarks/ordered-reductions/measure.py --baseline PINNED_PARENT \
  --timing --cpus 5 8 --rounds 24 --output /tmp/reductions-timing.json
```

The [receipt](../benchmarks/ordered-reductions/verification.json) retains both tokenizer encodings, exact reference edits, source/packed/native artifacts, historical controls and raw timing samples.
