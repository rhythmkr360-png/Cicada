# Making checked browser drawing cheaper

Light Loom's default 12 threads make **1,764 math imports and 589 draw
imports per frame**: 576 lines, 12 beads and one clear. More math calls don't
necessarily mean math is the bottleneck. We measured the actual compiled
program, then replayed the same captured drawing commands without the
program's math. The shared host's work was worth improving, without merging
paths, approximating sine, or changing data sent by the application.

## What changed

Previously each stage import built/restored argument lists and drawing
arguments passed through two validation layers. The same shared primitive
implementation now has fixed-arity calls and one set of numeric checks for
the selected target. The stage still checks the active handler, owning mount
and frame budget **for each attempted primitive**, before validation. The
original standalone Canvas target still accepts finite values outside the
stage's ±1,000,000 limit.

Each mounted context remembers at most one fill and one stroke CSS string.
A repeat of the red channel is a cheap hint for saving a color, **not** a
cache key: all four original numeric channels have to match an already valid
tuple before a string is reused. This avoids continually saving four values
when colors change on every call. Every assignment to Canvas, every path and
every draw is still issued in the original order. This matters for external
context changes, interleaved shapes and translucent overlaps.

## Same module, before and after

Two separate Chromium runs, each with 24 interleaved paired rounds of 16
frames after warm-up. Both variants in a run use the same 360 × 184 CSS-pixel
fixture on the same machine; the Node launcher and browser were pinned to
CPUs 3–4. Numbers are median milliseconds of **CPU time submitting a frame**.

| Scene | Run 1: old → new | Run 2: old → new | New faster in paired rounds |
| --- | ---: | ---: | ---: |
| Loom, 3 threads | 0.368 → 0.208 | 0.163 → 0.108 | 19/24; 24/24 |
| Loom, 12 threads | 1.333 → 0.808 | 0.655 → 0.416 | 24/24; 24/24 |
| Loom, 22 threads | 1.464 → 0.921 | 1.452 → 0.848 | 24/24; 24/24 |
| Independently authored changing-color scene, 433 draws | 0.694 → 0.645 | 0.606 → 0.565 | 13/24; 15/24 |

The default 12-thread Loom picture took **about 37–39% less time to submit** in
these runs. Absolute timing varied substantially between runs; compare
within a run. The changing-color scene renders overlapping rectangles,
disks and translucent lines. Its medians improved about 7%, but the result
was much noisier; it is not a general 7% speed claim. For the default scene,
an independent JavaScript controller using the same improved checked host
took 0.730 / 0.372 ms versus Cicada's 0.808 / 0.416 ms. We did **not** beat
JavaScript on this scene.

### What the controls tell us

- **No Canvas paint:** The Wasm and JS scene run unchanged against a context
  that counts each Canvas operation. The active/scope/budget, colors and
  argument checks still run. At 12 threads Cicada moved 0.851 → 0.630 and
  0.509 → 0.378 ms; the improvement is not solely a raster effect.
- **No scene math:** Capture one real compiled frame on a separate mount;
  replay the ordered primitive tape through each checked host. At 12
  threads this fell 0.939 → 0.633 and 0.513 → 0.333 ms. Replaying the
  corresponding low-level Canvas method calls/properties without the bridge
  took 0.277 and 0.158 ms. These replays have different instruction streams,
  and are diagnostics, not a subtraction assigning exact costs.
- **No color cache:** Keep the new fixed-arity checks, but format the CSS
  string every time. Default-scene medians were 1.066 / 0.554 ms versus
  0.808 / 0.416 ms with the full update. Reusing the exact string helped
  on top of reducing bridge overhead. On the changing-color scene neither
  optimization establishes a reliable per-frame win.

## Correctness, authoring and limits

At DPR 1 (desktop) and DPR 2 (390 px touch viewport) the old host, new
host, no-cache control and independent JavaScript produced identical full
pixel-buffer hashes for both fixtures, at their initial and advanced states;
the checked and raw replays matched the original captured picture. The
[actual Light Loom entry-point verifier](../benchmarks/web-stage/verification.json)
also reproduced all 32 prior pixel snapshots across served/offline delivery
and desktop/touch, including pointer, slider, pause/resume, resize and
reduced-motion sequences. The [older orbital demo](../benchmarks/wasm/browser-verification.json)
still works served and offline. Unit tests cover clamping, signed zero, NaN,
surplus arguments, valid legacy magnitudes, restoration after external style
writes, rejection of a moved/rebound canvas and the per-attempt budget.

Light Loom is still **1,254 bytes of Wasm** and **905 app-specific o200k_base
tokens** (JS 856). This change is in the shared browser adapter; it requires
no application rewrite and saves no source tokens. The standalone HTML grew
from 35,667 to **37,350 bytes**. The legacy orbital Wasm is also unchanged.
No per-draw batching, fewer Wasm imports or reduced pixel count is claimed.
Timing excludes presentation, network, startup and guaranteed raster
completion. Phone-sized layouts are not physical Android performance tests.

## Reproduce

With Python 3, Node, Playwright, Chromium and git history containing
`30e121afd3bc4a0e2554c99b3957b4edc8e77d59`:

```sh
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-stage-costs/compare.cjs
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-stage/verify-browser.cjs
CICADA_CHROMIUM=/path/to/chromium node benchmarks/wasm/verify-browser.cjs
python3 -m unittest discover -s tests -p test_stage_draw_contract.py -v
```

For the two pinned runs, prefix the browser benchmark command with
`taskset -c 3-4 env` (Linux; select available cores on your own machine).
The harness reads old host sources from local git, compiles the independent
[overlap fixture](../benchmarks/web-stage-costs/overlap.cicada) through the
shipped CLI, checks pixel/operation equality, and records input hashes,
every round and both medians. Timing isn't a CI pass threshold.

[Primary paired results](../benchmarks/web-stage-costs/primary.json) ·
[independent repeat](../benchmarks/web-stage-costs/repeat.json) ·
[benchmark harness](../benchmarks/web-stage-costs/compare.cjs).
