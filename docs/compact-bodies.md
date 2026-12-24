# Compact signatures, scoped bodies and block maps

These optional source forms reduce repeated type annotations and statement
braces and allow a typed array element to be computed by a statement block.
They lower to the existing typed functions, scopes, loops, operations and
ownership rules; no new packed instruction, implicit conversion or runtime
helper is introduced.

## Omitted named types mean integer

```text
:names
@1:add(x,y){^x+y;}
@2:scale(v:D,j)d=v[j]*2.0
```

The first signature is exactly `@1:add(x:i,y:i)i`; the second is
`@2:scale(v:D,j:i)d`. Omission of the named parameter or return type means
ordinary signed wrap64 integer (`i`), **not** inference from uses and not
dynamic typing. Explicit types, stable numeric function IDs, aliases, generic
element/array types and old packed signatures still work. Generic functions
must still use explicit `t/a` (or a record field type parameter) in their
signatures as before. The shorthand is named-source only; the old numeric
grammar and implicit entry script are unchanged. Foreign declarations
continue to require every argument and return type explicitly, including
foreign declarations following a shorthand function.

## One scoped statement

```text
?x>0:!x;:!0;
~count<4:count+=1;
for j in 4:!j;
```

The colon introduces one ordinary statement instead of braces. Its lexical
scope, control flow and cleanup are exactly those of a one-statement braced
body. This works for named `?` and `~`, counted `for` and checked rolling
windows. An optional `:` else contains one statement or a normal braced
block. Mixed forms are allowed: `?cond{yes;}:no;` and
`?cond:yes;:{no;}`. A leading colon before the main braced body is
unnecessary and rejected. A nested unbraced else attaches to the nearest
unmatched if, like ordinary structured conditionals; use braces to specify
a different association. Local declarations and `using` owners end with
their scoped body, and returns still leave their enclosing function.
Comparison chains retain their checked, short-circuit semantics.

## Compute an array with a statement body

```text
:names
@1:reading(index){^index-2;}
missing,last:=0;
using data:I=map j in 5{
 value:=reading(j);
 ?value>=0:last=value;:missing+=1;
 yield last;
};
for j in l(data):!data[j];
!missing;
```

Run `python3 cicada.py run examples/compact-body.cicada --ownership checked`.
Output is 0, 0, 0, 1, 2 and finally 2 (the number of missing readings), one
per line. This expresses the carry-forward array and missing-value count in
one pass, not a map pass plus a separate counting pass.

A block map has the shape `map j in n{statements;yield E;}`. It requires the
same explicitly typed array initializer/return as expression-form
`map j in n:E` (I/D/B or generic a). The integer count evaluates once; the
result is freshly allocated before entering the body. Negative/unsupported
allocation sizes trap before any body statements; zero runs no statements.
For every ascending j in [0,n), execute the ordinary statements and then
exactly one final scalar yield, matching the array element type. The
iteration index is read-only; body locals are scoped to that iteration.
The destination owner cannot be referred to through its new source name
before the form finishes. The yielded scalar is stored before local
`using` owners are released. Captured scalar updates and otherwise permitted
calls and array writes retain their source order; ordinary checked ownership,
borrow exclusivity and back-edge rules still apply.

A block map does not support a function return from its partially built
array body, even in a nested conditional. Use one final yield or factor an
ordinary helper function. The terminal `yield` word is contextual only at
the top level of this new body. Outside a block map, function aliases and
variables named yield retain their ordinary meaning. Captured names and
aliases named yield can appear in the yielded expression (e.g. `yield
yield(j);`). At the terminal statement, `yield(E);` yields the grouped
expression E; to invoke a function alias named yield as a separate
statement inside the block, use its stable `@id(...);` call instead. A
direct top-level map body statement beginning with yield is reserved for
the final value. Existing source has no such body and is unaffected.

Expression-form map, all other declarative reductions and previous
explicit signatures/bodies remain compatible. The default type and scoped
body forms produce exactly the same packed AST/native images as their
fully written equivalents; the block map is a fresh ordinary loop, not
necessarily byte-identical to a separately authored manual loop.

## Exact measurements

The [matched benchmark](../benchmarks/compact-body/verify.py) measures the
original complete meter (all 17 report fields per meter at both thresholds)
and a separate sensor calibration/carry-forward/alert run report. It applies
actual snapshot-bound fragment edits and verifies source/packed native
results at O0, O2, O3, Os. Public tokenizer counts distinguish raw authored
source, plain prompt plus exact edit, and actual compiler full and compact
model payloads plus edit. No paid model inference, billing or comprehension
measurement is claimed.

The same full meter, in its readable canonical top/bottom spelling, counts
as follows using o200k_base (cl100k_base raw counts also shown). The two
complete columns include the actual model input and reference edit reply,
not just source; the full and compact options are both measured:

| Variant | Raw o200k | Raw cl100k | Full whole + edit | Compact whole + edit |
|---|---:|---:|---:|---:|
| Previous | 705 | 697 | 1,163 | 1,100 |
| Default integer signatures | 695 | 687 | 1,163 | 1,097 |
| Scoped single statement | 697 | 689 | 1,169 | 1,106 |
| Block map | 700 | 692 | 1,178 | 1,110 |
| Combined | 682 | 674 | 1,184 | 1,113 |
| Previous, whitespace-only compact style | 670 | 662 | 1,128 | 1,065 |
| Combined, same whitespace style | 648 | 640 | 1,150 | 1,079 |

The combined syntax removes 23 raw source tokens from the readable meter
(3.3%), maintaining target/report fields and passes. On the fixed cold
compact whole payload, the new guide overhead is 36 tokens including model
packet differences; 23 are offset by shorter source, leaving 13 additional
tokens. Default signatures alone save three complete compact-context
tokens. Reuse of these forms across larger programs may amortize the
one-time syntax explanations, but actual AI usage and success are
unmeasured. Whitespace-only controls apply the same lexer-token-preserving
formatting independently to each comment-free benchmark source, retaining
the exact packed/native code. They are **not** a language syntax or model
comprehension improvement, and the 648-token formatted source has not yet
reached the 500-token target. The old compiler's actual full and compact
model messages for identical previous source, tasks and context modes
are byte-identical to the current compiler's model messages.

On the independent 50-array sensor report, the readable Cicada raw count
falls 227 → 206 (Python 195, Rust 254). The plain prompt + edit falls
288 → 267 (Python 253, Rust 312); compact whole-context rises 470 → 508,
full whole-context 497 → 538. The additional feature explanations cost
more than the saved source on this smaller pipeline. All 3,314 values at
each threshold match Python and Rust, including every repaired reading,
calibrated value, alert streak and unchanged input value.

All seven meter variants match each of the 2,176 exact outputs at both
thresholds; the prior packed meter and its native bytes are unchanged at
all four build levels. Type defaults, single-statement body syntax and
formatting-only controls produce identical packed/native artifacts to
their explicit equivalents. Block maps preserve the report algorithm
and ownership, with a different frontend AST. See the [receipt](../benchmarks/compact-body/verification.json)
for both tokenizer counts, full/focused/slice model metrics, host-selector
counts, exact patch and source/output hashes.

The fresh-process checked -O3 meter timing (60 interleaved rounds on each
pinned CPU, including startup/allocation/report output, excluding compile)
was:

| CPU | Previous | Block map only | Combined |
|---|---:|---:|---:|
| 5 | 9.129 ms | 9.685 ms | 8.817 ms |
| 8 | 4.575 ms | 4.526 ms | 4.537 ms |

CPU 5 was noisy (middle-half ranges roughly 7–12 ms across variants).
The paired median previous/combined ratios were 1.015× and 1.016×,
31/60 and 35/60 faster respectively. Map-only results are mixed
(0.977× and 1.031× paired). These do not establish a meaningful runtime
advantage or regression. All 360 measured output reports matched.
Every raw timing sample is preserved; no Rust speed comparison is
claimed.

The full compiler regression suite passed 551/551 tests with Vulkan
validation; the final compact-guide and syntax checks also passed all
19 focused tests after guide wording was shortened. All 46 historical
packed/native pairs, 16 eight-worker images, two validated GPU shader
binaries and the native stage-1 bootstrap remain identical.



```sh
python3 -m unittest discover -s tests -p test_compact_body.py
python3 benchmarks/compact-body/verify.py --baseline PINNED_PARENT \
  --output /tmp/compact-body.json
# When no other work is running on these allowed CPUs:
python3 benchmarks/compact-body/verify.py --timing-only \
  --output /tmp/compact-body.json --cpus 5 8 --rounds 60
```
