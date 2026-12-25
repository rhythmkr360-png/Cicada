# Experimental WebAssembly range optimization

The opt-in `--web-opt-ranges` flag improves ordinary checked scalar code and
[compact borrowed arrays](web-compact.md). It is independent of the image
algorithm and does not alter the JavaScript bridge, storage representation,
native backend, or default Wasm output. It requires `--web-compact`. All
existing demo binaries remain unchanged unless rebuilt with the explicit
flag.

## Reproduce the fast photo kernel

```sh
python3 cicada.py wasm examples/web-photo-compact/grade.cicada \
    --web-compact --web-layout grade=u8,u8,u32 --export grade \
    --web-opt-ranges -o /tmp/grade-fast.wasm
```

The module exposes the same `grade` function and v2 storage contract, so
existing clients can substitute it without changing their input/output
buffers. To try it in the existing modular photo lab, build directly to
`examples/web-photo-compact/grade.wasm`, then serve the repository with
`python3 -m http.server 8000 --bind 127.0.0.1` and open
`http://127.0.0.1:8000/examples/web-photo-compact/`. That deliberately
replaces the local generated module; `python3 examples/web-photo-compact/build.py`
restores the baseline files. The verification script also creates and tests
a temporary self-contained optimized HTML edition without changing the repo.

## What Star Thought changes

1. **Loop guard and checked fallback.** In a canonical counted loop, the
   counter starts at zero and is copied then incremented once per iteration.
   The analysis admits immutable index aliases built from literal affine
   integer expressions such as `2*j+1`, or successful scalar expressions
   with a proven bounded interval. It evaluates the original trip-count
   expression exactly once. Before the fast loop, it tests a nonzero signed
   count within 2^26 and checks both interval endpoints against each relevant
   array length, with unsigned wide comparisons. Literal affine coefficients
   are capped at 2^31−1, so guard arithmetic cannot overflow. Modular i64
   addition/multiplication in the original expression is unchanged; affine
   endpoints within the validated span prove its final wrapped value is safe.
   If the guard fails, it enters the existing checked loop instead of trapping
   early. A zero or negative count still executes no iterations.
2. **Scalar range analysis.** The compiler conservatively computes signed
   integer and floating ranges across statements, simple comparisons, joins
   and internal call returns, and treats possible NaNs separately. Assigned
   loop variables widen to unknown. Unproven operations, recursive summaries
   and overflow are handled conservatively. It eliminates narrow unsigned
   stores' representability checks only when successful RHS values are known
   to fit. It does not remove checks merely because the previous pixel or
   sensor reading was valid. Signed division by a literal positive power of
   two becomes a logical shift only for proven nonnegative values.
3. **Exact compact scalar lowering.** If every successful floating input is
   known to lie inside signed i32 range, its float-to-i64 conversion can run
   `i32.trunc_f64_s` followed by signed extension: NaN still traps; a float
   outside the proof uses the original i64 operation. Simple conditional
   assignments of existing scalar locals or literals can use Wasm `select`.
   Both value operands are pure, so selecting instead of branching preserves
   evaluation, including the original scalar condition, signed zeros and
   NaNs. This does **not** replace floating clamp with min/max or approximate
   the arithmetic.

Each fast memory operation retains the original expression evaluation
order and scalar arithmetic. Bounds checks are omitted only for the admitted
sites in the successful guard arm; remaining checks are still executed.
The checked loop fallback keeps the original dynamic bounds and unsigned
store checks, including earlier valid writes and the first trap rather than
a premature failure at loop entry. Its scalar function calls may use
universally proven scalar lowering. The per-entry descriptor, layout and
overlap checks are always retained. Array descriptors cannot rebind under
checked ownership. An invalid or out-of-range narrow store still traps
instead of truncating. This is not a blanket unsafe optimization switch.

The recognizer fails closed for mismatched counted-loop ASTs, changed
counter or iteration slots, ambiguous numeric aliases, unsupported dataflow,
nested loops (eligible independent inner loops may still optimize),
out-of-budget expressions and overly large coefficients/loops. Compile-time
analysis has conservative limits on function-call depth, alias walks and
loop size/number. Static interval facts describe **successful** values;
they do not permit suppressing an expression that could independently trap.
No instruction-count limit or scheduler is added to the browser.

The `cicada.web-ranges.v1` custom section records emitted optimization-site
counts. In the sample photo kernel, it lists two versioned loops, nine
bounds eliminations in fast arms, four proven narrow-store check removals,
one division shift, two selects and one i32 conversion. These are static
code sites, not a claim that each executes equally often.

## Matched browser measurements

One desktop Chromium 156.0.8078.159 session, 24 randomized-order paired
rounds after warmup. The photo and sensor run twelve repetitions per
round; integer adjacent average runs twenty-four. Both Wasm versions have
the exact same source, inputs, outputs, allocation layout and bridge.
Each JS baseline uses corresponding typed arrays and the identical
algorithm. All output values were compared after every round. These
measure warm algorithms, not full app FPS or startup, and transfer timings
are reported separately.

| Workload | Baseline Wasm | Optimized Wasm | Typed-array JS |
|---|---:|---:|---:|
| Photo exposure/contrast + histogram (92,160 pixels) | 2.208 ms | **0.975 ms** | 1.225 ms |
| Photo including copies in and out | 2.204 ms | 1.000 ms | — |
| Sensor calibration + sum (180,000 readings) | 0.567 ms | 0.383 ms | **0.333 ms** |
| Integer adjacent averages (180,000 neighbors) | 0.192 ms | 0.098 ms | 0.098 ms |

- Photo: about **2.27× faster** than the previous compact kernel; about 20%
  less time than direct byte/U32 JS on this measured task. This is not an
  overall claim that Cicada is faster than JavaScript.
- Independent floating sensor calibration: 1.45× paired improvement,
  but tuned JS remained faster.
- Independent adjacent average: 1.87× paired improvement, about even with
  the JS byte implementation. No floating clamp or conversion is involved.
- Each workload won all 24 paired rounds against its previous Wasm
  compiler output. The photo kernel grows from 1,564 to 2,150 bytes; the
  additional code includes the fallback. The compact data buffers remain
  identical at 553,088 bytes in the photo test.

The [browser verification](../benchmarks/web-ranges/verify-browser.cjs)
also loaded the real modular UI and a temporary standalone edition using
the optimized Wasm at desktop and mobile-touch viewport sizes, verified
all 276,480 RGB components and 32 histogram bars per sample edit, keyboard
and touch controls, reset/original, local file loading, and no unexpected
network requests. The matched timing rounds additionally checked 13,271,040
photo RGB components, 1,536 bins, 8,640,000 sensor outputs and 8,640,000
neighbor averages. Physical phones, Safari and Firefox were not tested.
The measured cases are not a proof of universal speedup. Full raw values and
binary hashes are in the [receipt](../benchmarks/web-ranges/verification.json).

[Regressions](../tests/test_wasm_ranges.py) run actual Node/Wasm modules,
compare native and packed photo results and native independent workloads,
and exercise empty/negative/huge counts, short output/input with earlier
effects, reversed slopes, wrapping arithmetic, modified and disjoint
lexical slots, narrow overflow, exact signed zero/NaN behavior, 192
randomized failure/output traces, and 121 floating edge pairs. Existing
scalar, v1 and v2 outputs are checked for exact identity with the flag off.

```sh
python3 -m unittest discover -s tests -p 'test_wasm*.py'
# With Playwright and local Chromium available:
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-ranges/verify-browser.cjs
```
