# Browser UI and typed arrays in the same module

With `--web-ui --web-compact`, a Cicada event handler can process a whole
array and update the page without calling JavaScript per element or handing
raw memory pointers to application code. Each UI instance keeps its own
typed buffers across events. The compiler, compact allocator, DOM bindings
and optional range optimizer are the same ones used by the existing web
targets. Scalar UI v1 and compact-only Wasm artifacts are unchanged.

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
parses unsigned ASCII decimals into integer microseconds, checks
0.001–1000 ms and up to three decimal places, validates the target FPS and
computes effective FPS, mean, worst duration, missed frames and four deadline
buckets. Blank lines, CR/LF, leading/trailing horizontal whitespace and a
single initial UTF-8 BOM are accepted. Other formats and invalid/truncated
numbers get an error instead of a partial report. The file limit is
256 KiB and the trace limit is 32,768 frames. No general string library
is implied by this numeric byte parser.

Three slots hold the source bytes, parsed microseconds and four bucket
counts (`u8,u32,u32`). Source bytes are parsed once per load, then later
target/skip/reset events operate on the persistent numeric data. There
is **one Wasm instance per mounted trace**, not separate UI and compute
modules. Trusted page JS opens only the file the user selected and mounts
the controller; it does not parse durations, count frames or compute the
statistics. Files are neither sent nor saved.

The included 18-frame **synthetic** example averages 46.1 effective FPS.
At a 60 FPS target it missed 10 deadlines; its four bucket counts are
8, 8, 1 and 1. Actual device FPS isn't measured by this example. Equality
with the exact deadline counts as within budget; the comparison uses
integer microseconds × target FPS rather than rounded displayed decimals.

## What was measured

In the [Chromium receipt](../benchmarks/web-ui-buffers/verification.json),
changing the target on 32,768 readings took **0.086 ms** per warm event in
Cicada and **0.094 ms** in the [matched typed-array JS controller](../benchmarks/web-ui-buffers/reference.mjs).
This is a small difference (Cicada lower in 16/20 paired batches), not a
claim about whole-site or all-JS speed. The JS version uses the same
indexed loop and integer bucket comparisons. Event dispatch, numeric
processing and DOM text writes to attached hidden panels are included;
file parsing, initial compilation, layout and paint are **not**.

The Wasm module is 3,378 bytes, and the complete offline page is 33,481
bytes. Cicada controller source is **809 o200k tokens** versus **592** for
JS (801 versus 591 with cl100k). JS gets a shorter parser using built-in
text decoding, regular expressions and string operations. The benchmark
doesn't show a token win for Cicada on this text-heavy program. Counts
include comments and formatting; shared host adapters and markup are
excluded on both sides. These are not model billing numbers.

Six new [Node/Wasm tests](../tests/test_wasm_ui_buffers.py) compare source,
unoptimized and packed modules to JS on valid and invalid traces, including
the frame-count limit. They check contracts and alias rejection before any
handler store, slot copying/type/lifetime, reentrant event suppression,
failure cleanup and the original bill splitter's binary identity. The
[browser verifier](../benchmarks/web-ui-buffers/verify-browser.cjs) opens
real files in Chromium, compares deadline boundaries and seven targets at
32,768 frames, rejects oversized files without replacing the previous trace,
and checks invalid/recovery, keyboard/touch and no external requests.
It covers offline and HTTP pages at desktop and mobile viewport sizes,
not physical Android/iOS hardware, Safari or Firefox.

```sh
python3 -m unittest discover -s tests -p 'test_wasm_ui*.py'
# Playwright + Chromium + tiktoken for the timing/real-browser verifier:
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-ui-buffers/verify-browser.cjs
```
