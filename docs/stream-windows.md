# Adjacent streams, complete blocks, and integer divmod

Cicada's named frontend supports common streaming and integer arithmetic
without materializing intermediate slices or quotient/remainder records.
Star Thought lowers these forms to the existing checked scalar/array AST
and ordinary native code.

```text
using values:I=map j in 7:j*2;
using differences:I=map prev,x in adjacent(values):x-prev;
using sums:I=map lo,hi in blocks(values,3):sum of values[lo:hi];
q,r:=divmod of -19,4;
!q,r,l(differences),differences[0],l(sums),sums[0],sums[1];
```

Run `python3 cicada.py run examples/stream-windows.cicada --ownership checked`.
It prints -4, -3, 6, 2, 2, 6, 24. The original values are
0, 2, 4, 6, 8, 10, 12; the differences array has six 2s and the complete
three-element block sums are 6 and 24. The final unpaired block element
12 is intentionally excluded.

## Consecutive scalar snapshots

Use `for [j,]prev,x in adjacent(A){body}` or a single-statement colon
body. A is a named scalar array (I, D, B, or a concrete generic array).
The optional j is the **second absolute element index**, beginning at 1
and ending before the length of A. Capture the array length once.
For length less than two, there are no iterations and no element
read, even for the first element.

For a nonempty pair stream, the first previous snapshot is A[0]. Every
iteration captures the next element A[j] once; prev is the earlier
snapshot. Thus each source element is read only once during traversal,
apart from any ordinary reads requested by the user body. This is
streaming adjacency, not rereading A[j-1] after a previous write. For
example, writing A[j] in the current body does not change what the next
iteration observes as prev; writing a future element can change its
future snapshot.

The index and both scalar snapshots are read-only, and the named source
cannot be rebound inside the body. Ordinary element writes and calls are
subject to the existing ownership/borrow rules. There is no new slice,
array owner or hidden second traversal. Early returns and local
`using` cleanup work as with ordinary counted loops.

```text
for j,prev,x in adjacent(values){
 !j,x-prev;
}
```

`map [j,]prev,x in adjacent(A):E` builds a fresh explicitly typed array
with one element for each pair, in order. Result position j-1 corresponds
to input position j. The existing scoped map body
`{S;yield E;}` is allowed: the pair is captured before the body, the
yield is stored before local owner cleanup, and outer returns from a map
body are disallowed. The original source is neither cloned nor moved.
The result length is max(0,l(A)-1).

## Complete half-open blocks

`for [j,]lo,hi in blocks(A,w){body}` partitions the index range of a
named aggregate into **complete, nonoverlapping** blocks. A is normally
a scalar array; a flat record's length can also define numeric block
bounds (ordinary record field indexing still needs a literal). The
integer width expression w is evaluated once, then aggregate length is
observed once. If w<=0 or greater than length, there are no blocks.
Trailing elements smaller than one full block are deliberately ignored,
rather than padded, clipped into a smaller block, or silently added.

For positive w, the optional j is a zero-based block ordinal,
lo=j*w and hi=(j+1)*w. Bounds are absolute, half-open, and never
exceed the captured length. The lowering advances the block endpoints
by w and does not materialize a slice. Neither the index/bounds nor the
named source can be rebound in the body; element writes and calls keep
their normal ownership checks. The block stream itself reads only
length, not any elements. It is valid to use the bounds for any
ordinary computation, not just summation.

```text
for j,lo,hi in blocks(values,3){
 total:i=sum of values[lo:hi];
 !j,total;
}
```

`map [j,]lo,hi in blocks(A,w):E` similarly creates a fresh typed result
with exactly l(A)/w elements when w>0, or zero for a nonpositive width.
Each term evaluates once per block, including the existing directly
nested typed sum and scoped map-block forms. The source is retained.
All inner element operations retain their checks; the stream does not
grant unchecked access.

## Signed quotient and remainder

`q,r:=divmod of a,b;` (also accepted with an explicit shared `i`
annotation) declares two distinct integer locals. Operands are evaluated
once left to right; pure local/literal reads need no private snapshot,
while other expressions, including calls and checked element reads, are
captured once. Neither result is in scope in either operand.

The quotient truncates toward zero using ordinary signed integer
division. Division by zero and the nonrepresentable MIN_I / -1 quotient
trap, just as a normal division does. After a successful division,
r=a-q*b under exact wrap64 arithmetic gives the ordinary signed
remainder, with the sign of the dividend (or zero). Thus -19/4 gives
q=-4, r=-3, unlike floor-based division/remainder for negatives.

This lowering contains only one division; it calculates the remainder
from the quotient rather than dividing twice. It has no tuple owner,
extra runtime call or new packed opcode. Handwritten code using the
same quotient/remainder reuse remains a valid equivalent, and the
ordinary / and % operators are unchanged. New forms are contextual;
existing locals and function aliases named adjacent, blocks or divmod
remain legal.

## Reproducing the measurements

The [benchmark](../benchmarks/stream-windows/verify.py) compares the
unchanged full meter, single-feature ablations, an explicit version
using the same algorithms, and the combined shorthand. Both complete
meter thresholds are checked against the independent oracle.

Two independent reports use the 1024×574 NASA Blue Marble luminance
raster. The first quantizes each pixel using a positive step derived
from the preceding pixel, accumulates exact quotient/remainder totals,
adjacent difference energy and position-weighted statistics. It
compares ordinary repeated reads and two divisions, manually cached
previous values, manually reused quotient, and the new adjacent/divmod
syntax. The second computes every full-row or half-row sum and compares
repeated endpoint multiplication, manually incremented extents and the
complete-block stream. Both preserve every reported value.

```sh
python3 -m unittest discover -s tests -p test_stream_windows.py
python3 benchmarks/stream-windows/verify.py --baseline PINNED_PARENT \
  --photo blue-marble.jpg --output /tmp/stream-windows.json
# After other tests finish, on permitted logical CPUs:
python3 benchmarks/stream-windows/verify.py --baseline PINNED_PARENT \
  --photo blue-marble.jpg --output /tmp/stream-windows.json \
  --timing-only --cpus 5 8 --rounds 60
```

### Exact outputs and tokenizer measurements

All complete meter variants, including the individually enabled forms
and the manually expressed equivalent algorithms, preserve the 2,176
report outputs at both thresholds (750 and 700). The source and packed
versions build to identical machine-code images at -O0/-O2/-O3/-Os.
The unchanged pinned parent also builds each **new packed** program to
the same image: no new wire instruction is needed. The previous source
and packed outputs, historical receipts and old source names remain
unchanged. Formatting-only controls preserve the lexer sequence and
every native image.

The following raw counts use both public tokenizers. Compact whole,
literal target and cold totals include the actual model text, task
instruction and exact scripted edit reply; cold totals charge catalog
discovery when used. This is not model inference, measured language
comprehension or billed usage.

| Meter variant | Raw o200k / cl100k | Compact whole + edit | Literal target + edit | Cold best |
|---|---:|---:|---:|---:|
| Previous readable | 620 / 617 | 1,162 | 571 | 703 |
| Divmod only | 618 / 615 | 1,172 | 571 | 703 |
| Blocks only | 612 / 609 | 1,178 | 612 | 744 |
| Adjacent only | 607 / 604 | 1,161 | 571 | 703 |
| Equivalent ordinary source | 669 / 664 | 1,203 | 591 | 723 |
| Combined shorthand | 597 / 594 | 1,234 | 612 | 744 |
| Previous formatting-only | 589 / 585 | 1,131 | 568 | 700 |
| Combined formatting-only | 571 / 566 | 1,208 | 609 | 741 |

The readable complete program loses 23 raw o200k tokens (3.7%); the
formatting-only control loses 18. The combined source remains above
the 500-token objective. Sharing the map contract, iteration binding
rules and common semantic reminders reduces the new candidate's
compact whole payload from the initial 1,268 to 1,234, and literal
target payload from 637 to 612, without changing the previous
compiler's actual model messages. Still, combined whole and literal
target costs are higher than the previous source. They must not be
reported as total model-token savings. The adjacent-only form is
effectively neutral in complete compact tokens; its shorter source
and covered semantics are useful independently.

The independent adaptive-luminance quantization report compares all
four outputs, exact for every one of the 53 vector cases (1,264
outputs including unchanged input values per threshold) and all
587,776 real image pixels, at modulus 16 and 24. At modulus 16 the
four real image statistics are 3854260, 747087, 86199794 and
1261615523914. At modulus 24 they are 2831970, 1135998,
86199794 and 1094089790300. No floating-point approximation or
dropped pixel is used.

For complete-block sums, the checked vector cases exercise block
widths 3 and 5 (1,436 and 1,294 values including retained inputs).
On the full raster, widths 1024 and 512 produce 574 and 1,148
complete blocks, respectively, and all corresponding sums and
counts match an independent oracle. The actual CLI literal patch
changes width 1024 to 512. The focused tests additionally cover
nonpositive and overlength widths, empty adjacency, signed divmod
overflow/zero traps and ordered side effects.

| Independent report | Raw o200k / cl100k | Compact whole + edit | Literal target + edit | Cold best |
|---|---:|---:|---:|---:|
| Quantization indexed, two divisions | 119 / 118 | 329 | 373 | 335 |
| Quantization cached predecessor | 137 / 136 | 353 | 397 | 359 |
| Quantization cached, one quotient | 138 / 137 | 354 | 398 | 360 |
| Quantization adjacent/divmod | 106 / 105 | 364 | 408 | 370 |
| Blocks multiply endpoints | 61 / 58 | 327 | 373 | 333 |
| Blocks manually advance endpoints | 83 / 82 | 370 | 416 | 376 |
| Complete blocks shorthand | 41 / 41 | 328 | 374 | 334 |

For quantization the shorthand cuts the equivalent manually optimized
source by 32 raw tokens, but has 10 extra complete compact tokens
because of the grammar reminders. For the block sums, raw savings
are 20 versus natural multiplication and 42 versus explicit offset
induction; compact whole payload is essentially tied with the
original multiplication and 42 tokens smaller than the explicit
offset version. The extra explanation is counted, not removed from
the protocol or treated as model knowledge for free.

### Paired native timing

Sixty balanced interleaved fresh-process -O3 runs per version on
each of two pinned logical CPU IDs, with identical independent stdout
verification. The parent compiler built the old and manually expressed
sources. For image reports, process startup, input byte reading, fresh
array construction, native computation and stdout remain in the timing;
the JPEG-to-luminance preparation is outside all versions equally.

| Workload / variant | CPU 5 median ms | CPU 8 median ms |
|---|---:|---:|
| Meter previous | 4.396 | 4.425 |
| Meter divmod only | 4.275 | 4.341 |
| Meter blocks only | 4.352 | 4.403 |
| Meter adjacent only | 4.324 | 4.393 |
| Meter explicit same algorithms | 4.347 | 4.287 |
| Meter combined shorthand | 4.199 | 4.271 |
| Quantize once, repeated reads/two divides | 7.080 | 7.140 |
| Quantize once, cached previous/two divides | 7.097 | 7.291 |
| Quantize once, cached previous/one quotient | 5.734 | 5.731 |
| Quantize once, adjacent/divmod | 5.663 | 5.767 |
| Quantize eight times, repeated reads/two divides | 33.158 | 33.609 |
| Quantize eight times, cached previous/two divides | 32.881 | 33.196 |
| Quantize eight times, cached previous/one quotient | 21.023 | 21.168 |
| Quantize eight times, adjacent/divmod | 20.971 | 21.428 |
| Block sums once, multiply endpoints | 4.446 | 4.570 |
| Block sums once, advance endpoints by width | 4.348 | 4.444 |
| Block sums once, blocks | 4.390 | 4.383 |
| Block sums four times, multiply endpoints | 7.134 | 7.282 |
| Block sums four times, advance endpoints by width | 7.084 | 7.046 |
| Block sums four times, blocks | 6.820 | 7.001 |

The combined full meter's paired speedups over previous are 1.047×
and 1.025× (49/60 and 41/60 faster, about 4.5% and 2.5% less elapsed).
Compared with the ordinary source already expressing the same algorithms,
the paired ratios are 1.039× and 1.016×. Individual variants are small;
divmod is the most consistent, and adjacent alone is near-neutral.
This is a source/lowering improvement, not a claim that existing
unchanged programs generally run faster.

The independent quantization report's one-quotient shorthand gives
1.255× and 1.256× paired speedups on a single report (about 20% less
elapsed, 60/60 and 59/60 faster) versus the natural two-division baseline.
Eight reports on the same loaded image amortize input setup: 1.594×
and 1.573× (about 37% and 36% less elapsed, all 60 pairs on both CPUs).
Manually expressed quotient reuse has essentially the same speed,
as expected; caching the previous value alone is not a consistent
performance win. Thus the clear gain is removing redundant division,
not a general native-code or GPU speedup over unrelated algorithms.

For a single complete-block report, the paired effects are near-neutral.
With four reports, the new stream takes about 4% less elapsed than
the repeated-multiplication baseline (1.041×/1.041× paired,
43/60 and 42/60 faster). The manually advanced endpoints are close;
do not extrapolate a large speedup from this modest result. Repeated
reports still include all printed outputs and input setup, not an
isolated kernel timer.

The [verification receipt](../benchmarks/stream-windows/verification.json)
retains all raw samples, paired summaries, both tokenizers and model
prompt hashes, explicit guard replay, exact checked inputs and native
image evidence. All 2,400 timed processes matched stdout. The final
core implementation passed 578/578 regression tests with Vulkan
validation, no skips, and all 39 focused stream/context/guide/fragment
tests passed after the wording-only guide deduplication. Historical
controls preserved 46 native/packed pairs, 16 eight-worker images,
both validated SPIR-V shaders and the native self-hosting bootstrap,
plus typed-particles and owned-meter across all four build levels
and the optional C backend.
