# Fused streaming accumulator updates

Use one ordinary ordered loop to compute several independent statistics
from a stream, window or array. The seeded update statements below shorten
common extrema and consecutive-run updates without hiding a traversal or
introducing a workload-specific runtime operation.

```text
using values:I=map j in 10:j*j%7;
best,peak,streak,events,longest,total,count:=0;
for j,x of values{
 top best,peak:x,j;
 total+=x;
 runs streak,events,longest:x>=2{count+=1;}
}
!best,peak,total,count,events,longest;
```

Run `python3 cicada.py run examples/aggregate-updates.cicada --ownership checked`.
The six output values are 4 (best), 2 (first best index), 19 (sum), 5
(number at or above 2), 2 (runs), 4 (longest run). The same statements
work with ordinary range loops, `for j,x of A` and rolling-window bodies.
They are also valid individually outside a loop. They use explicitly
declared local accumulators; there is no hidden state between statements
or loops, no allocation, and no additional input visits.

## Seeded extrema

`top best:E;` and `bottom best:E;` update an existing mutable numeric
i/d local if the candidate E is strictly greater or less, respectively.
The numeric candidate has the same type as best and is evaluated once.
A local or literal may be reread after the comparison because the
comparison cannot mutate that value; other expressions are captured in
a private scalar temporary. Equal scores (including signed zeros) and
unordered floating comparisons leave the seed/previous value unchanged.
The existing IEEE binary64 comparison semantics, including behavior of
NaN, infinities and exceptions, are preserved. Nothing implicitly resets
a seed, even when no element improves it.

`top best,index:E,J;` (or bottom) also updates a distinct existing
mutable integer index. On a strict win, the stored score is updated
first; then J, of type i, is evaluated once and assigned to index.
J is not evaluated on a loss or tie. An ordinary integer +0 identity checks the index type even in packed input; optimized machine code drops the addition, avoiding a temporary or hidden cast. For example:

```text
best:=-1;index:=-1;
for j,x of values{top best,index:x,j;}
```

This is a **statement update**, not the existing `top j in n:E` or
`top of A` expression, which returns a first absolute index using the
first visited score or -1 for empty input. The explicitly seeded update
is useful when a maximum, its index, and other accumulators must be
computed in the same pass. It also supports existing generic numeric
specializations without weakening type checks.

## Consecutive predicate runs

`runs streak,events,longest:P;` updates three distinct existing mutable
i locals. You supply their seeds, normally all zero; this allows a
stream to continue across multiple loops or chunks.

The boolean condition P is evaluated once (with the same short-circuit
and chained-comparison semantics as an ordinary `?` condition).
If true, Star Thought lowers the statement to these ordered operations:

```text
events+=i(streak==0);
streak+=1;
?streak>longest{longest=streak;}
```

If false, only `streak=0;` is executed. Integers retain Cicada's normal
wrap64 arithmetic, including on deliberately unusual seeds or overflow;
there is no saturating counter or implicit positivity check. With
nonnegative, nonoverflowing states and zero seeds, events counts
transitions into a nonempty run and longest is the greatest observed
consecutive true length.

Write `runs streak,events,longest:P{S}` to execute an ordinary scoped
statement block S **after** the three true-case updates. It is skipped
entirely on false. S can compute other statistics, call functions, write
checked arrays, use lexical `using` owners and return under normal
ownership rules. For instance, the same predicate can count selected
values and add excess without evaluating it twice:

```text
runs streak,events,longest:x>=cut{
 count+=1;excess+=x-cut;
}
```

A missing or invalid target, repeated target, wrong scalar type, or an
attempt to rebind a read-only iteration variable/managed owner is
rejected. Rolling input borrowing remains checked; these statements
cannot bypass ownership, array-bound or scalar checks. Existing locals
and function aliases named top, bottom or runs still work in their
original syntax. No new packed opcode, runtime instruction or
backwards-incompatible source reservation is introduced.

## Reproducing the measurements

The [benchmark](../benchmarks/aggregate-updates/verify.py) compares the
complete meter report at thresholds 750 and 700, both public tokenizer
counts, complete warm/cold context including the scripted literal patch,
and an independent raster statistics workload. The latter reports
seeded max/index, sum, threshold count, excess, consecutive-run count
and longest run, treating the luminance raster as an ordered
one-dimensional stream (runs may cross a row boundary). It compares
three ordered passes, ordinary manually fused one-pass code, and one
pass with the new shorthand; it does not compare unlike algorithms
or assert that a compiler update alone makes an existing program faster.

```sh
python3 -m unittest discover -s tests -p test_aggregate_updates.py
python3 benchmarks/aggregate-updates/verify.py --baseline PINNED_PARENT \
  --photo blue-marble.jpg --output /tmp/aggregate-updates.json
# Run after other tests finish; choose permitted CPU IDs.
python3 benchmarks/aggregate-updates/verify.py --baseline PINNED_PARENT \
  --photo blue-marble.jpg --output /tmp/aggregate-updates.json \
  --timing-only --cpus 5 8 --rounds 60
```

### Token and correctness results

Both meter thresholds retain all 2,176 output values, verified against the
existing independent meter oracle. New readable and formatting-only
source packs to ordinary NRL1; whitespace-only variants preserve the
lexer sequence and all compiled images. At -O2, -O3 and -Os the complete
shortened meter has exactly the previous native machine-code bytes, not
merely similar behavior. -O0 includes the typed integer-identity
operation; every output still matches. The pinned parent compiler also
builds each new packed program to the exact same native bytes in all four
modes.

The following are local public-tokenizer counts, not actual model
inference or billed usage. Each model total includes the actual
snapshot-bound literal patch request and exact scripted edit reply;
cold totals choose a sufficient complete retrieval strategy and charge
catalog discovery where used.

| Meter variant | Raw o200k / cl100k | Compact whole + edit | Literal target + edit | Cold best |
|---|---:|---:|---:|---:|
| Previous readable | 659 / 656 | 1,136 | 571 | 703 |
| Seeded updates | 620 / 617 | 1,162 | 571 | 703 |
| Previous formatting-only | 625 / 621 | 1,102 | 568 | 700 |
| Seeded updates formatting-only | 589 / 585 | 1,131 | 568 | 700 |

The new raw readable source removes 39 tokens (5.9%), with 36 fewer in
the formatting-only control. The whole source has **not** reached 500
tokens. The extra grammar guidance raises the complete compact whole
payload by 26 tokens, so this is not a whole-prompt saving. Known-target
and best cold literal edits remain unchanged. The prior parent compiler
and this compiler produce identical model messages on the original
source, and the literal-only guard accepts the same exact threshold patch.

The independent image report's separate, manually fused, and shorthand
forms are independently checked on 53 vectors (including empty, negative,
overflow-boundary, equal, and threshold-sensitive values) for 1,365
values at each of two thresholds. The original NASA Blue Marble JPEG
(1024×574) contributes 587,776 luminance values. At the original bright
threshold 192 the exact seven statistics are best 215, first index
197101, runs 338, longest 33, sum 18200297, bright count 1463 and excess
3188. Threshold 200 has independently verified different values.
No pixels or report fields are omitted.

| Independent report | Raw o200k / cl100k | Compact whole + edit | Literal target + edit | Cold best |
|---|---:|---:|---:|---:|
| Three-pass ordinary | 131 / 128 | 394 | 438 | 400 |
| One-pass ordinary | 130 / 127 | 367 | 411 | 373 |
| One-pass integer-identity expansion | 132 / 129 | 355 | 399 | 361 |
| One-pass shorthand | 94 / 90 | 379 | 423 | 385 |

The shorthand saves 37 raw o200k tokens and 15 complete compact tokens
relative to the separate implementation. Relative to already fused
ordinary source, raw tokens shrink substantially but the explanatory
card costs more than the source saving in the complete model payload.
The explicit identity expansion uses a braced max-update body, avoiding
the single-statement-body guide as well. Its exact packed AST equals the
shorthand; the natural ordinary fused implementation's -O2/-O3/-Os
machine-code images are also identical to the shorthand. The extra
integer identity enforces the index type, and optimized code removes it.

Source and prompt hashes, both tokenizer tables, exact report output
hashes and native hashes are in the
[verification receipt](../benchmarks/aggregate-updates/verification.json).

### Native timing

Sixty balanced interleaved fresh-process -O3 executions per variant on
each pinned logical CPU, including process startup, input/array setup
(where applicable), computation and stdout, excluding compilation:

| Workload / variant | CPU 5 median ms | CPU 8 median ms |
|---|---:|---:|
| Full meter previous | 4.456 | 4.280 |
| Full meter shorthand | 4.412 | 4.317 |
| Raster one report, three-pass | 6.607 | 6.519 |
| Raster one report, ordinary fused | 5.612 | 5.576 |
| Raster one report, shorthand fused | 5.598 | 5.464 |
| Raster eight reports, three-pass | 29.188 | 28.960 |
| Raster eight reports, ordinary fused | 19.183 | 19.023 |
| Raster eight reports, shorthand fused | 19.020 | 19.024 |

The previous and shortened full meter -O3 binaries are identical;
the paired ratios 1.000× and 0.992× show no runtime improvement or
meaningful regression. The separate-versus-fused independent image
report has a real algorithmic benefit: one pass instead of three. The
single-report paired speedups are 1.178× and 1.189×, or about 15–16%
less elapsed time (59/60 and 57/60 faster). With eight repetitions
on the same loaded image, amortizing the shared input setup, the
paired speedups are 1.532× and 1.537×, or about 35% less elapsed
time (60/60 faster on both CPUs). This repetition still includes
program startup, checked element operations and all report output;
it is not isolated kernel time.

The ordinary fused and shorthand fused native code bytes are identical
at -O3, and the paired timings versus ordinary fusion are effectively
neutral. The gain comes from expressing the fused algorithm conveniently,
not an improvement to the backend on unchanged source or a general
claim against Rust. Every one of the 960 timed processes' stdout results
matched the independent oracle. All quartiles and individual paired
times are retained in the receipt.

The final frozen implementation passed 571/571 regression tests with
Vulkan validation and no skips, plus all seven focused new accumulator
tests. The historical 46 packed/native artifact pairs, 16 eight-worker
images, two validated SPIR-V shaders, and native self-hosting bootstrap
remain byte-identical; checked typed-particles and owned-meter source
and packed outputs match at all four native build levels and in the
reference C backend.
