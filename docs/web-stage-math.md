# Exact, lazy math reuse in browser stages

When an animation uses the same angles every time it draws a shape, Cicada
can remember their exact browser-computed results. In the [Light Loom
demo](../examples/web-light-loom/math.html) all 12 threads use the same 49
column angles to bend under the pointer. With caching, the first frame asks
the browser for those 49 sine values **once**, not 12 times. Later frames
reuse them. The two angles that also depend on the thread or time still go
to the browser for every point. The source, visible behavior, and JS host
are unchanged.

## Use it

Add `--web-cache-math` to `--web-stage` or `--web-stage-batch`:

```sh
python3 cicada.py wasm examples/web-light-loom/loom.cicada \
  --web-stage-batch --web-cache-math --ui-prelude \
  --export init --export event --export frame -o loom.wasm
```

The flag is **off by default**. It does not add language syntax or change
other targets. Download the bundled demo as a single HTML file, or run
`python3 examples/web-light-loom/build.py` and open
`examples/web-light-loom/math.html`. The bundled Wasm is 1,777 bytes
(previous packet version: 1,711); its standalone page is 42,476 bytes
(previous: 42,388). Same app + bootstrap + bindings token count: 905 Cicada
versus 856 for the independent JS implementation, excluding shared libraries.

## What qualifies

- Only `sin`, `cos` and `atan2` from the standard stage math interface;
  never drawing, DOM, state or application calls. Their contract is the
  stable, pure browser `Math.*` implementations, not user-supplied,
  time-varying or side-effecting substitutions to a raw Wasm import.
- A checked, zero-based counted inner loop with a literal 2–256 trips.
  The compiler verifies the numeric AST for named and packed programs.
  Calls must depend only on the iteration index and literals, possibly
  through immutable local names, integer-to-double conversions, and
  nontrapping arithmetic. Mutable locals, parameters such as time or pointer
  position, possible trapping conversions, and unproven control flow keep
  the original call. Outer-variable data is **not** presumed stable.
- A separate per-call-site table indexed by the proved counter, not a hash
  or rounded floating-point argument. The first *reached* call for a slot
  evaluates the exact original expression and browser function. No work is
  moved ahead of a branch, zero-trip loop, short-circuit condition or trap.
  Only finite results are cached, in full binary64 precision (including
  negative zero and subnormals); infinities and NaN results never hit the
  cache. Nothing substitutes a polynomial or approximates `Math.sin`.
- At most 16 sites and 4,080 bytes of table/flag space per module; sites that
  don't fit remain ordinary calls. Packet stages reuse a reserved, otherwise
  empty tail of their existing fixed 64 KiB memory; scalar stages that
  benefit allocate one private 64 KiB Wasm page. No image buffers, shared
  memory, extra JS callbacks or mutable tables are exposed by the stage
  adapter. Instances never share values. If no site qualifies, the flag
  emits **the identical module**, without allocating memory. Canvas scope,
  draw limits, UI capability and error cleanup remain the host's job.

## Measurements

Default Loom (12 threads), per-frame **math imports**: 1,764 before; 1,225
during its first cached frame; **1,176 after warm-up**. Independent
[five-ring animated dial](../benchmarks/web-stage-math/dial.cicada):
1,200 before; 560 cold; **400 warm**. A rotating sweep version changes
every angle: 1,200 either way and byte-identical Wasm. These are counts of
calls, not claims of equivalent percentage gains in render time.

Warm desktop Chromium 156, two separate runs on different pinned logical
CPUs. Each cell is the median milliseconds per complete frame callback
through checked Canvas command submission, including ordered packet replay:

| Scene | Packet, runs 1 / 2 | Cached, runs 1 / 2 | JS, runs 1 / 2 | Cached beat packet in paired rounds |
| --- | --- | --- | --- | --- |
| Loom, 3 threads | 0.129 / 0.097 | 0.165 / 0.094 | 0.176 / 0.094 | 18/30, 18/30 |
| Loom, 12 | 0.824 / 0.401 | 0.724 / 0.395 | 0.737 / 0.385 | 21/30, 20/30 |
| Loom, 22 | 1.395 / 0.744 | 1.297 / 0.704 | 1.322 / 0.680 | 18/30, 22/30 |
| Radial dial | 0.355 / 0.218 | 0.344 / 0.199 | 0.386 / 0.209 | 17/30, 25/30 |
| Rotating sweep (identical Wasm) | 0.378 / 0.215 | 0.395 / 0.206 | 0.378 / 0.198 | 15/30, 19/30 |

Paired variants rotate in balanced orders (18 frames per timing sample
after warm-up). The zero-change sweep illustrates substantial timing noise.
The 12-thread medians improved about 12% in one run and 1.5% in the other;
small scenes can lose. JS and Wasm trade places across runs. JS here is an
independent implementation of the same formulas, not a hand-tuned lookup
table baseline. These are not startup times, GPU completion times, displayed
FPS, real-phone results, or a language-wide speed claim.

The actual demo passed 32 complete pixel-buffer comparisons against JS
(eight control/pointer/resize/motion states, offline/HTTP, desktop/390 px
touch layout). Natural animation, pause and resume also worked. A separate
non-instrumented timing run and untimed import-counting passes verified the
three scene variants. Physical phones, Firefox and Safari were not tested.

[First run](../benchmarks/web-stage-math/primary.json) ·
[Second run](../benchmarks/web-stage-math/repeat.json) ·
[Actual demo pixel checks](../benchmarks/web-stage-math/entry-verification.json).

```sh
python3 -m unittest discover -s tests -p test_wasm_stage_math.py -v
python3 examples/web-light-loom/build.py
# Node + Playwright, optionally set CICADA_CHROMIUM to your Chromium binary:
node benchmarks/web-stage-math/compare.cjs
node benchmarks/web-stage/verify-browser.cjs --cache-math
```
