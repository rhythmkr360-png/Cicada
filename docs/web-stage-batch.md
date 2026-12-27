# Submit Canvas drawings in order, in groups

[Try the offline Light Loom](../examples/web-light-loom/batch.html) (download
and open in a browser). A normal frame draws 576 lines, 12 dots and a
background. The ordinary stage calls JavaScript separately for each of those
589 operations. With `--web-stage-batch`, the **same Cicada source** writes
them into a private buffer. At the end of this frame, the browser adapter
reads the buffer once and issues those same 589 Canvas calls, in order.
It does not combine paths, approximate curves, or change how translucent
shapes overlap.

Batching took less CPU time on the 12- and 22-thread scenes we tested, but
**more** on the three-thread scene and a second scene with overlapping shapes.
The scalar [stage](web-stage.md) stays the default.

## Use it

```sh
python3 cicada.py wasm examples/web-light-loom/loom.cicada \
  --web-stage-batch --ui-prelude --export init --export event --export frame -o loom.wasm
```

Choose `--web-stage-batch` **instead of** `--web-stage`. Supply the result
to the existing `mountUI` with the same canvas, bindings and state. On HTTP,
ship `web/cicada-stage-batch.mjs` alongside the other reviewed host modules.
Or run `python3 examples/web-light-loom/build.py` to create both complete
offline pages. No JavaScript command encoder, hand-built vectors or changes
to the Cicada drawing loop are needed. This is an internal typed drawing
buffer, not a way for the app to pass arbitrary arrays, text, images or DOM
nodes to the stage.

| Light Loom | Scalar stage | Batch stage |
| --- | ---: | ---: |
| Compiled module | 1,254 B | 1,711 B |
| Complete offline page | 38,409 B | 42,388 B |
| Additional Wasm drawing memory per mount | 0 | 64 KiB |
| App source, bootstrap and same HTML bindings (o200k_base) | 905 tokens | 905 tokens |

The JavaScript app and its bootstrap and bindings cost **856 tokens**.
Neither controller's token count includes shared runtime code, command-line
build flags or generated artifacts. The source is unchanged, not magically
shorter. [Token breakdown](../benchmarks/web-stage/tokens.json).

## Frames, errors and compatibility

- The new marker is `cicada.stage-batch.v1`. The compiler privately lowers
  `clear`, `circle`, `rect` and `line`; those functions are no longer
  scalar host imports. It supports named and packed source and helpers
  linked from another Cicada module. Stage handler signatures, UI status
  checks, scalar targets and older compiled modules remain unchanged.
- The instance owns one nonshared, fixed-size Wasm page. Each packet holds
  at most **768 attempts**. The little-endian layout is a 16-byte header
  (count, in-frame flag, attempts remaining, reserved) and aligned 80-byte
  records (tag and up to nine f64 arguments). Only the private adapter binds
  typed views. It rejects missing/shared/wrong-sized/replaced or detached
  memory; `mountUI` does not return the instance, memory, writer or views.
  Wasm cannot execute while its packet is being synchronously replayed.
- All attempts count, even invalid ones. Draw only inside a frame. Bad
  arguments (nonfinite or outside ±1,000,000, negative size/radius or
  nonpositive stroke width) produce a no-op and a −1 status; valid draws
  return 0. Finite colours/alpha are clamped by the same Canvas adapter.
  When a return value is used, checked Wasm computes it at the call site;
  when it is discarded the host can validate once at replay. The stage
  checks mount ownership and the **8,192 attempts/frame** budget for every
  record, not just once per packet. Attempt 8,193 stops the frame.
- The stream flushes on capacity, before a DOM-visible UI or clock operation,
  and on frame return. Pure math and private state-slot operations aren't
  barriers. Synchronous reentrant UI events are ignored; ownership loss
  stops later draws. A full-chunk flush is one extra import; draining the
  final chunk piggybacks on the frame return.
- This is not a paint transaction. A later program trap, nonzero return, or
  draw-budget failure preserves the earlier valid drawings. If the host
  itself throws or finds an unknown opcode or malformed status-bearing
  record during replay, the valid **prefix stays painted**, the offending
  and later records do not complete, the prefix is not retried, and the
  mount fails. A malformed count is rejected before reading the records.
  Canvas exceptions happen on replay rather than at the original guest
  instruction. The fixed scope and guardrails are for trusted local code,
  not a sandbox for untrusted Wasm; they do not limit arbitrary guest CPU.

## Measured result, not an FPS claim

Warm CPU milliseconds per frame from the scheduled callback through Canvas
submission. Values are **first Chromium launch / independent repeat** on the
same machine; medians within each run. Smaller is better.

| Scene | Draw attempts → groups | Scalar Cicada | Batch Cicada | Matched JavaScript |
| --- | ---: | ---: | ---: | ---: |
| Loom, 3 threads | 148 → 1 | 0.178 / 0.207 | 0.214 / 0.250 | 0.280 / 0.181 |
| Loom, 12 threads | 589 → 1 | 0.928 / 0.966 | 0.827 / 0.832 | 0.798 / 0.733 |
| Loom, 22 threads | 1,079 → 2 | 1.680 / 1.665 | 1.583 / 1.466 | 1.281 / 1.345 |
| Interleaved translucent rects, circles and strokes | 433 → 1 | 1.185 / 1.254 | 1.237 / 1.303 | 1.217 / 1.223 |

At 12 threads, batching won **16/24 paired rounds in each launch** versus
scalar Cicada. The timings include generating the geometry, filling and
validating records, flushing, and issuing all Canvas operations. The JS
references compute the same geometry and use the same checked Canvas stage.
The batching experiment does **not** eliminate every Wasm/JS crossing:
the default Loom frame still calls its sine/cosine imports 1,764 times and
four private-state operations. The 22-thread frame flushes once at 768 and
replays the final 311 on return.

Tests compared full RGBA buffers against scalar and independently written
JavaScript scenes, including input and alpha overlap. The real served
batch page and offline bundle also matched eight complete pixel snapshots
each on desktop and touch layouts (32 checks total). These cover pause,
resume, speed and thread controls, pointer cancellation, resize and reduced
motion; the normal browser scheduler was checked separately. No unexpected
requests. The touch viewport is emulated Chromium, **not a physical Android
phone**. The timings exclude startup, presentation and GPU/raster completion.
No frame-rate or universal speed advantage is claimed. Results will vary by
browser, device and scene.

[Raw measurements](../benchmarks/web-stage-batch/primary.json) ·
[Repeat](../benchmarks/web-stage-batch/repeat.json) ·
[Actual entry-point verification](../benchmarks/web-stage-batch/entry-verification.json) ·
[Regression cases](../tests/test_stage_batch.py)

To reproduce with Node, Playwright and Chromium installed (add CPU affinity
appropriate to your machine if desired; the recorded runs used Linux CPUs
3–4), run from the repository root:

```sh
python3 examples/web-light-loom/build.py
python3 -m unittest discover -s tests -p test_stage_batch.py -v
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-stage/verify-browser.cjs --batch
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-stage-batch/compare.cjs
```

Timing order is rotated across the three implementations: 12 warm-up rounds,
24 measured paired rounds, 16 frames each at 360 × 184 CSS pixels, DPR 1.
The DPR 2 touch run checks correctness only. Import counting is a separate,
untimed pass.
