# Rolling windows and concise ordered comparisons

Named source can express a rolling integer sum, chained conditions and two-value scalar minima/maxima using familiar names. These forms lower into the existing typed AST and native operations; there are no new wire opcodes, allocation routines or application-specific helpers.

## Rolling integer windows

```text
using data:I=map j in 5:j+1;
for start,total in rolling(data,3){
 !start,total;
}
```

Run with `python3 cicada.py run example.nr --ownership checked`. It prints the start/value pairs (0, 6), (1, 9), (2, 12), with one integer per line.

- Syntax: `for start,total in rolling(A,width){body}`, where A is a named, live integer array (`I`). This is not a general collection iterator and does not support float, boolean or record inputs.
- Evaluate width once, then observe the array length. A width <=0 or >length gives **no windows**; an empty array always gives no windows. No element is read in those cases.
- For a valid width, yield every complete contiguous window in ascending start-index order. Start and sum are read-only local scalar bindings. The first window uses an ordered sum; subsequent windows subtract the outgoing cell and add the incoming cell. Every sum is modulo 2^64 (ordinary Niral signed i64 wrap); this is exactly equivalent to recomputing each window under modular integer addition. O(n) cell reads overall and O(1) extra scalar state, with no extra array or allocation. A direct early return does not compute a further window.
- Source compilation/packing requires `--ownership checked`. The input cannot be rebound, element-written, or passed to a direct or transitive writer during the user body. Checked call-wide writer exclusivity rules reject writable overlapping parameter aliases. Checked loop-back ownership agreement rejects moving/releasing the live input on a surviving path; an actual function return can consume or release a locally owned array as usual (including generated `using` cleanup). Other proven-distinct arrays can be written, and read-only calls or nested rolling windows can read the input. Width evaluation happens before this body restriction.
- Cached sums are sound under those conditions; changing the array during iteration and retaining old sums is deliberately unsupported. A packed result is ordinary explicit loops and has no remaining source-only markers. Keep checked ownership when linking its callers to retain the same borrowing contract. The unchecked legacy numeric/manual grammar is unchanged.

## Ordered chains in conditions

```text
value:=15;
?10<=value<20{!value;}
~0<=value<20{value+=1;}
```

A sequence of `< <= > >=` in a named `?` or `~` condition compares adjacent values. Operands are evaluated left to right once, and a failed comparison skips later operands. Numeric types must match across adjacent comparisons (use explicit casts as elsewhere). It may be combined with `&&`, `||` and parenthesized `!` in conditions. The `~` guard is reevaluated at each surviving loop iteration. An ordered comparison on NaN is false, as before.

This feature only applies to condition atoms; it does not change numeric source, equality precedence, or arbitrary expression/return/call-argument syntax. For example, use `result:=F;?0<x<=9{result=T;}`, not `result:=0<x<=9;`. Prior valid comparisons retain their original parse and behavior.

### Direct lowering for stable intermediate values

The current frontend lowers chained ordered comparisons whose **every middle
operand is a local slot or numeric literal leaf** to the normal
short-circuit conjunction. For example, `10<=value<20` packs the same as
`10<=value&&value<20`; no temporary boolean or nested conditional is needed.
A scalar local can be reread immediately after a successful ordered comparison
without an observable second evaluation. End operands can still be effectful:
they execute at their original position, and a failed comparison still
prevents a later call, checked access or trap. All strict comparison and
unordered-NaN behavior is retained, including signed zeros.

Compound intermediate operands (even apparently pure arithmetic; also calls,
indexed loads, casts, unary operations) retain the original exactly-once
temporary-based lowering. Invalid nested chains and uses outside the
condition-only grammar remain invalid. A pure eligible chain can have
a different packed AST/native image on **recompilation**; previous packed
programs work unchanged, and their compiled images remain identical. The
source spellings, source context and patch spans remain unchanged.

The new [independent verification](../benchmarks/direct-chains/verify.py)
rechecks the historical meter sources and a real 1024×574 NASA Blue Marble
image exposure classifier. The latter uses integer and double chained
conditions, multi-comparison chains, `&&`, `||` and `!` and verifies all
587,776 output pixels against an independent Python oracle. The optimized
chain and matching grouped ordinary expressions are packed/native
byte-identical at all four optimization levels. The old packed versions still
compile byte-identically to their parent results. Both meter thresholds
continue to match every one of the 2,176 output values. This pass changes no
source or tokenizer counts (758 ordinary, 748 chain-only, 707 original
compact, 705 compact with canonical top/bottom).

### New native timing for the direct lowering

Sixty interleaved fresh-process pairs per pinned CPU, exact same source
between parent and work, -O3, include process startup, allocation, workload
and output but not compilation:

| Workload | CPU 5 parent → work (ms) | CPU 8 parent → work (ms) |
|---|---:|---:|
| Meter, chains only (748 tokens) | 4.813 → 4.182 | 4.594 → 4.037 |
| Meter, canonical compact (705 tokens) | 4.634 → 4.234 | 4.418 → 4.094 |
| Blue Marble classification (271 tokens) | 5.807 → 4.162 | 6.321 → 4.504 |

Paired median old/new speed ratios are 1.140×/1.129× for the chain-only
meter (57/60 and 56/60 faster), 1.091×/1.084× for the compact meter
(57/60 each), and 1.393×/1.399× for the photo (60/60 and 57/60 faster).
The unchanged ordinary meter at 758 tokens takes 4.066 and 3.919 ms:
the chain-only version is now within about 3% of its medians, rather than
the earlier material slowdown, but it does not yet beat the ordinary meter.
Equivalent grouped ordinary photo code (291 tokens) takes 4.195 and
4.458 ms; its compiled bytes and the new chain bytes are identical,
so the small measured difference is noise, not a further compiler advantage.
The photo timing omits optional file export; all pixels are independently
byte-verified in the untimed checks, and every measured stdout/checksum
matches. No timing of Rust or Python is claimed here.

The full 544-test suite passed with Vulkan validation, no failures or skips.
The 46 historic native/packed pairs, 16 eight-worker images, two validated
GPU shaders and native stage-1 bootstrap remain byte-identical. The [new
receipt](../benchmarks/direct-chains/verification.json) records exact old
and new packed/native hashes at O0, O2, O3, Os, both tokenizer counts,
the image fixture and oracle digests, and all 960 timed samples. Reproduce
with the pinned parent checkout and previously used Blue Marble JPEG:

```sh
python3 benchmarks/direct-chains/verify.py --baseline PINNED_PARENT \
  --photo blue-marble.jpg --output /tmp/direct-chains.json
# After other work finishes, on permitted CPU IDs:
python3 benchmarks/direct-chains/verify.py --timing-only --baseline PINNED_PARENT \
  --photo blue-marble.jpg --output /tmp/direct-chains.json --cpus 5 8 --rounds 60
```



## Two-value scalar extrema

```text
amount:=min of 12,8;
peak:=max of 3.0,7.0;
!amount,peak;
```

`min of a,b` and `max of a,b` are complete named initializer/return forms, not arbitrary expressions. Both operands evaluate exactly once, left to right. They require the same numeric type (`i` or `d`, or the corresponding generic specialization); result type may be inferred in a declaration. Strict ordered comparisons retain the first value on equal scores (including signed zero) or unordered comparisons. A first NaN stays; a later NaN does not win. The spellings are contextual and existing ordinary functions/local names called `min`, `max` or `rolling` are unchanged.

## Measured results

| Version | Raw source, o200k | Raw source, cl100k | Complete matched edit, o200k |
|---|---:|---:|---:|
| Previous Niral | 758 | 750 | 1,092 |
| New Niral | 707 | 699 | 1,141 |
| Matched Python | 807 | 804 | 852 |
| Matched Rust | 1,089 | 1,084 | 1,134 |

The meter source is 51 tokens smaller (6.7%) than the preceding pass and 158 smaller (18.3%) than the 865-token fused starting point. It is below Python and Rust on this **raw source** fixture, not in complete model context, and has not reached 500 tokens. The extra grammar increases complete matched edit cost by 49 tokens. The actual snapshot-bound whole/focused context plus scripted edit is 1,109→1,148 (host selector excluded and recorded separately).

For the independent 40-dataset rolling report the raw o200k count is 142→95 (33.1% smaller); Python 125 and Rust 177. The actual whole/focused compiler context plus reply is 390→380. The separate complete explicit-legend prompt plus scripted edit is 303→334 (Python 194/Rust 246). All 1,201 output values per language match the independent oracle before and after the edit. The meter comparison checks all 2,176 report values at both thresholds.

Fresh-process Niral-only -O3 timing (24 alternating pairs per pinned CPU; same full report, including startup/allocation/output, excluding compile) measured median 5.015→5.337 ms on CPU 5 (10/24 faster; paired median baseline/new 0.898×) and 4.789→5.341 ms on CPU 8 (5/24 faster; paired median 0.902×). Thus this shorter source **was slower on the measured workload**. These are convenience forms, not a default native optimization; the exact older source still compiles to the same packed/native bytes. No Rust/Python timing comparison or general speedup is claimed.

A separate [source-only ablation](../benchmarks/rolling-windows/ablation.py) verified all six variants against the same oracle at both thresholds and measured a balanced 24-round six-way comparison on CPUs 5 and 8:

| Source form | Raw o200k | CPU 5 median ms | CPU 8 median ms |
|---|---:|---:|---:|
| Previous source | 758 | 4.455 | 4.374 |
| Rolling only | 728 | 4.468 | 4.816 |
| Chains only | 748 | 5.404 | 5.277 |
| Scalar min only | 747 | 4.436 | 4.384 |
| Chains + min | 737 | 5.315 | 5.260 |
| All forms | 707 | 5.097 | 4.987 |

In this historical run the original chain lowering accounted for the largest measured slowdown; the min-only variant has effectively neutral timing and is a reasonable compact option if performance matters. Rolling-only results are mixed, so neither it nor the all-forms variant is a proven general speedup. The [ablation receipt](../benchmarks/rolling-windows/ablation.json) includes exact digests, full oracle evidence and all raw samples.

The full regression run passed 506/506 tests; a newly added eighth focused test passed separately via `PYTHONPATH=tests:. python3 -m unittest test_windows.WindowRuntime.test_project_transitive_writers_and_two_root_guard -v`. The 46 legacy packed/native pairs and 16 further eight-worker binaries, validated integer/float shaders and native bootstrap remained identical.

The [benchmark](../benchmarks/rolling-windows/measure.py) retains the exact matched previous full meter source, the same 128 meters, 14 days, 96 readings/day, all 17 report fields, and threshold edits 750→700. The demand loop remains linear and uses the same modular sums, but inserts its first complete window and then updates once per subsequent window rather than branching on every cell to determine completeness. Chained comparisons retain the same range boundaries, and scalar minimum retains the same load order and limit. The previously fused trend pass, nested row totals, exact tariff calculation, shift search and missing-data handling remain intact.

A separate independent rolling report checks first-best start, maximum sum, count in a bound and excess, all unchanged input values, and the 40→45 edit across 40 fixed and seeded datasets, including invalid widths, empty, ties and negative values. The matched Python and Rust reports also use a linear rolling algorithm; the independent oracle recomputes each window, with inputs bounded to avoid overflow. Dedicated compiler tests separately verify exact wraparound at signed i64 extremes, bounds and side-effects, nested windows, early cleanup and guarded multi-root source edits with imported writer rejection.

Full prompted counts include the actual syntax legend and exact scripted successful fragment reply. Separate compiler context counts include the actual snapshot-bound text and reply (host selector counted separately). No model was called, so these numbers do not establish actual model token usage or success rate.

```sh
python3 -m unittest discover -s tests -p test_windows.py
python3 benchmarks/rolling-windows/measure.py --baseline PINNED_PARENT --output /tmp/windows.json
# After other builds/tests finish, add interleaved timing if CPUs are permitted:
python3 benchmarks/rolling-windows/measure.py --timing-only --cpus 5 8 --rounds 24 --output /tmp/windows.json
```

See the [receipt](../benchmarks/rolling-windows/verification.json) for both tokenizer encodings, exact input/source digests, checked output hashes, source/packed images, historical controls and timing samples.
