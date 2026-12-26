# Browser UI and typed arrays in the same module

With `--web-ui --web-compact`, a Cicada event handler can process a whole
array and update the page without calling JavaScript per element or handing
raw memory pointers to application code. Each UI instance keeps its own
typed buffers across events. The compiler, compact allocator, DOM bindings
and optional range optimizer are the same ones used by the existing web
targets. Scalar UI v1 and compact-only Wasm artifacts are unchanged.

The optional [live UTF-8 binding layer](web-ui-text.md) uses the same
checked arrays and UI signatures for editable text and dynamic outputs.
Older apps that don't opt in retain their original behavior; their rebuilt
standalone HTML includes the newer shared adapter.

## Small working example

Count the readings at or above the on-screen threshold:

```text
:names
@1:init(a:I)i{
 cutoff:=num(1);hits:=count j in l(a):d(a[j])>=cutoff;
 ^display(2,d(hits),0);
}
@2:event(id,k,a:I)i=init(a)
```

```sh
python3 cicada.py wasm threshold.cicada --web-ui --web-compact --ui-prelude \
  --web-layout init=u8 --web-opt-ranges --export init --export event -o threshold.wasm
```

```html
<main id="app">
  <label>Threshold <input type="number" value="5" data-ci="1 number input"></label>
  <output data-ci="2 text" aria-label="Readings above or equal to threshold"></output>
</main>
<script type="module">
  import {mountUI} from "./web/cicada-ui.mjs";
  const app = await mountUI(document.querySelector("#app"), "./threshold.wasm", {
    buffers: [{storage: "u8", data: Uint8Array.of(2, 5, 9)}]
  });
  // Output: 2 at threshold 5; change the threshold to 8 and it becomes 1.
  // app.destroy() releases the slots and listeners.
</script>
```

Serve the three host modules from the same directory:
[cicada-ui.mjs](../web/cicada-ui.mjs),
[cicada-ui-buffers.mjs](../web/cicada-ui-buffers.mjs) and
[cicada-compact.mjs](../web/cicada-compact.mjs). Scalar-only pages still
need just the first one. `prepareUIModule(source)` can compile once for
repeated mounts. You can pass bytes, a compiled module, or a same-origin
HTTP(S) URL. Each mount instantiates its own memory and state; sharing
a compiled module does not share live data.

## Handler contract

- The combined init signature is `init(A, B, …)i`, with **1–16** ordered
  array arguments (`I`, `D`, `B`). Event is exactly
  `event(id:i, kind:i, A, B, …)i`, in the same slot order. Return zero on
  success. Both functions must be exported; `--ui-init` and `--ui-event`
  can choose other names, including packed numeric export aliases.
- The compiler emits a distinct `cicada.ui-buffers.v1` entrypoint section
  plus the existing `cicada.web-arrays.v2` signature/contract table. Both
  are required. Ordinary scalar UI still uses `cicada.ui.v1` and does not
  accept buffer options. Legacy word-array ABI v1 and Canvas are not part
  of the combined UI target.
- If either handler has a fixed `--web-layout`, that layout applies to
  **both** since they borrow the same persistent slots. Two conflicting
  explicit layouts are rejected. Without a fixed layout, the host chooses
  a compatible storage for each slot at mount. Checked bounds, aliasing
  rules, narrow-write checks, internal call-graph specialization and the
  opt-in `--web-opt-ranges` checked fallback are preserved.
- The same scoped UI permissions apply as in [the scalar UI guide](web-ui.md):
  no arbitrary HTML or JS, DOM selectors, network functions or Wasm file
  access. Native file selection is done by trusted page code on explicit
  user action. These are not security guarantees for adversarial code;
  trusted synchronous modules can still block the browser thread.

## Buffer ownership and lifetime

The ordered `buffers` option supplies one specification per argument.
Use `{storage, data}` to copy a matching **non-shared typed array**, or
`{storage, length}` to start zero-filled. Supply exactly one of data or
length. All lengths are element counts, not bytes.

| Cicada type | Storage | Initial data / snapshots |
|---|---|---|
| I | u8 | Uint8Array |
| I | u32 | Uint32Array |
| I | i64 | BigInt64Array |
| D | f64 | Float64Array |
| B | bool | Uint8Array containing 0 or 1 |

Each slot has a separate allocation, even if caller inputs are the same
array. Inputs are copied during mounting, not held as JS views; don't
change them until the mount promise resolves. Storage is limited to
64 MiB per slot and 256 MiB per instance including alignment. Slots keep
their size and type for the life of the mount. To change the shape,
destroy and remount; reuse the same compiled module if useful.

`app.readBuffer(index)` returns a **new typed array copy**.
`app.writeBuffer(index, typedArray)` copies the same type and length back
to that slot without automatically dispatching a UI event. These methods
are only present on combined mounts. Neither exposes raw memory or handles.
They require a live idle controller; host reads, writes and destruction
are rejected while a combined handler is active. Nested DOM events are
ignored during that call. On a handler trap/nonzero status, the mount
drops its listeners and slots. A failed init releases claims for a fresh
mount. As with scalar UI, previous DOM effects aren't rolled back.

## Frame Budget: local frame-time trace analyzer

```sh
python3 examples/web-frame-budget/build.py
python3 -m http.server 8000 --bind 127.0.0.1
# Open http://127.0.0.1:8000/examples/web-frame-budget/
```

Or download and open the self-contained
[standalone HTML](../examples/web-frame-budget/standalone.html) in a real
browser, not a source-file preview. It doesn't need a network connection.

Load a file containing one **duration in milliseconds per line**, like
`16.667` (not timestamps, FPS values or a general multi-column profiler
CSV). The [Cicada controller](../examples/web-frame-budget/frame.cicada)
calls the [ordinary text package](web-text.md) to parse unsigned ASCII
decimals into integer microseconds. Its parser accepts 0.001–1000 ms,
at most three decimal places, blank lines, CR/LF/CRLF, surrounding
ASCII spaces/tabs and one initial UTF-8 BOM. Invalid or truncated numbers
show an error, not a partial report. File limit: 256 KiB; trace limit:
32,768 frames.

Three slots hold source bytes, parsed microseconds and four bucket
counts (`u8,u32,u32`). Source bytes are parsed once per load. Subsequent
target/skip/reset events use the persistent numeric data. There is one
Wasm instance per mounted trace. Page JS opens the selected file and
mounts the controller; it does not parse numbers or compute statistics.
Files are neither sent nor saved.

### A strict overrun isn't necessarily a skipped refresh

Effective FPS comes from frame count divided by total time. The four
histogram counts and “strictly over budget” use the input decimals exactly:
a frame is over if `duration_in_μs × target_FPS > 1,000,000`. If you
subtract two timestamps each rounded to the nearest microsecond, the
duration can differ by up to **one** microsecond, not just half. So the UI
also reports **near deadline** (within ±1 µs, including the endpoints)
and **clearly over budget** (more than 1 µs past the deadline). Near
includes both slightly early and slightly late frames; these labels are
*not* three counts to add together. Refresh target, rather than the
display/compositor, defines these budgets.

| Synthetic trace | Strictly over | Near | Clearly over |
|---|---:|---:|---:|
| 600 × 16.667 ms at 60 FPS | 600 | 600 | 0 |
| 8.333 / 8.334 / 8.333 ms repeated 400 times at 120 FPS | 400 | 1,200 | 0 |
| 16.667 / 33.333 ms at 60 FPS (one two-refresh interval) | 2 | 1 | 1 |
| 8.333 / 16.667 ms at 120 FPS (one two-refresh interval) | 1 | 1 | 1 |

The included **synthetic** 18-frame example averages 46.1 effective FPS.
At 60 FPS it has 10 strictly over, 2 near and 8 clearly over, with histogram
counts 8, 8, 1 and 1. It's not a measurement of your device. Traces from
coarser clocks or other sampling schemes have different uncertainty; no
duration-only test proves what the display actually presented.

## What was measured

In the [headless Chromium receipt](../benchmarks/web-ui-buffers/verification.json),
32,768 durations (225,687 bytes) went from an in-memory File change
event to the first verified DOM result in **2.3 ms median**, 12 measured
loads after three warmups. This includes File.arrayBuffer(), destroying
the old controller, mounting a fresh Wasm instance, copies, parsing,
analysis and writing results. It excludes the OS picker, actual storage
I/O, first module compilation, layout and paint; there is no matched JS
file-load benchmark.

After loading, switching the target on 32,768 frames took **0.142 ms** per
warm input event in Cicada and **0.177 ms** in the [matched typed-array JS
controller](../benchmarks/web-ui-buffers/reference.mjs), Cicada lower in
14 of 20 paired batches. Both compute the same values and update attached
hidden panels. These are small desktop timing samples, not whole-page
latency, physical phone performance or a universal speed comparison.

| Counted source | o200k_base | cl100k_base |
|---|---:|---:|
| Current Cicada controller, including its two import lines | 524 | 523 |
| Matched JS controller with parser, same outputs | 646 | 645 |
| Cicada app-specific project manifest (in addition to controller) | 92 | 92 |
| Shared text package source (not per app) | 1,114 | 1,113 |
| Shared UI declaration source (not per app) | 339 | 339 |
| Machine-generated lock (not handwritten) | 385 | 386 |

This controller uses **122 fewer o200k tokens** than JS (18.9%); counting
its application-specific manifest as well gives 616 versus 646. The old
hand-parsed controller took 809 tokens versus its then-equivalent
592-token JS version; neither reported the new uncertainty counts. Token
counts are whole source files including whitespace and comments, excluding
the shared DOM adapter, markup, runtime and build tools on both sides.
Shared sources and review of a new dependency have real cost; this is
not a model-billing, first-attempt correctness or whole-project win.
The compiled module increased from 3,378 to **4,193 bytes**, and the offline
page from 33,481 to **35,126 bytes** in that measurement, before the
shared host gained live text bindings. The independent
[outline reader](web-text.md) is 359 o200k tokens of application source.

The [UI+buffer regressions](../tests/test_wasm_ui_buffers.py) include
packed and unoptimized comparisons and cover contracts, alias rejection,
slot lifetimes, recovery and the original bill splitter's binary identity.
[Text regressions](../tests/test_web_text.py) add real UTF-8, fixed
point, native O0/O3, wasm, lock and capacity checks. The [browser verifier](../benchmarks/web-ui-buffers/verify-browser.cjs) opens valid/invalid local
files, tests the frame limit and deadline fixtures, seven targets,
recovery, keyboard/touch and no unexpected network requests. Desktop and
390 px touch layouts passed in Chromium, offline and over HTTP. Physical
Android/iOS, Safari and Firefox were not tested.

```sh
python3 -m unittest discover -s tests -p 'test_wasm_ui*.py'
python3 -m unittest discover -s tests -p 'test_web_text.py'
# Playwright + Chromium + tiktoken for the browser verifier:
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-ui-buffers/verify-browser.cjs
```

For dynamic, actionable HTML rows see [bounded keyed lists](web-ui-lists.md).

The optional [compact layout declarations](web-ui-lists.md#concise-declarations)
expand text and list buffers into ordinary checked plans; explicit plans and
old Wasm signatures continue to work.
