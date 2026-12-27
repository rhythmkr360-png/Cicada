# Draw and handle controls in one WebAssembly instance

**Light Loom** is a working example: drag to bend the threads, adjust their
count or speed, and uncheck Animate to hold the picture still. Its form logic,
phase, curves, colours, particles and draw commands are written in
[loom.cicada](../examples/web-light-loom/loom.cicada); JavaScript connects the
compiled module to one canvas and a few native controls.

- Download and open [the standalone HTML](../examples/web-light-loom/standalone.html) in a browser. It works without a server or external assets.
- Or run `python3 -m http.server 8000 --bind 127.0.0.1` in the repository and open
  `http://127.0.0.1:8000/examples/web-light-loom/`.
- Try the [opt-in batched drawing comparison](web-stage-batch.md) or download the [batch offline edition](../examples/web-light-loom/batch.html). The scalar edition remains the default.
- Rebuild the modules and offline pages: `python3 examples/web-light-loom/build.py`.

## Compile and mount

```sh
python3 cicada.py wasm examples/web-light-loom/loom.cicada \
  --web-stage --ui-prelude --export init --export event --export frame -o loom.wasm
```

```js
import {mountUI} from "./web/cicada-ui.mjs";
const root = document.querySelector("#loom");
const app = await mountUI(root, "./loom.wasm", {
  canvas: root.querySelector("canvas"),
  state: [0n, 1, 0],  // thread count (i), speed (d), integrated phase (d)
  onError: console.error,
});
// When the component is removed: app.destroy().
```

The trusted page chooses the actual canvas and HTML controls. Its markup
grants each control only the capabilities it needs: for example,
`data-ci="1 number input"` on a range input and `data-ci="4 text"` on an output.
Layouts, labels and styling remain HTML/CSS. There is no app-specific frame
callback, JS animation loop or second Wasm instance.

`--web-stage` enables one new scalar ABI, **cicada.stage.v1**. The compiler
emits exactly one stage metadata section and checks these exported signatures:

| Export | Arguments | Result |
| --- | --- | --- |
| init | none | i, 0 on success |
| event | binding ID i, event kind i (input 1, change 2, click 3) | i, 0 on success |
| frame | elapsed seconds d, delta seconds d, CSS width d, CSS height d, pointer X d, pointer Y d, pressed b | i, 0 on success |

Use `--ui-init`, `--ui-event`, and `--stage-frame` to name other exports
(including packed names). An explicitly locked project can import functions
from separate Cicada modules; only the root's requested exports are exposed.
Source prelude aliases are optional. No signatures or bytes change in previous
Wasm targets. `--browser --web-ui` by itself still does **not** mix them.
Stage v1 intentionally excludes compact/legacy arrays, text buffers and lists.
An optional [exact math cache](web-stage-math.md) recognizes repeated trig
arguments in bounded counted loops and leaves changing arguments alone.

## What each part owns

- **Cicada:** interpret input, store typed per-instance state, make drawing
  decisions, call clear/circle/rect/line with colours and geometry, and
  request animation with
  `@95:play(on:b)i=extern("cicada.stage","play")` from init/event.
  The existing scalar `cicada.browser` math imports are available. Frame
  code receives finite geometry and a centred pointer until touched.
- **Browser adapter:** reserve the canvas and controls for one mount, size the
  backing pixels, forward pointer and DOM events, and schedule at most one
  frame at a time. Movement uses actual RAF timestamps: the first/resumed
  delta is zero and later deltas clamp to 50 ms. Hidden time is not replayed.
  While paused or reduced motion is requested, a change to a control,
  pointer or size repaints once without advancing time. A hidden document
  schedules nothing. Resize and pointer listeners and outstanding animation
  frames are removed on destroy or fatal failure.
- **Limits and errors:** one connected, unbound HTML canvas inside the root;
  draw calls are allowed only inside an active frame. Invalid non-finite
  numbers, arguments over 1,000,000 in magnitude, negative radii/sizes or
  nonpositive line widths return -1 without issuing that primitive; colour
  channels/alpha retain the original Canvas ABI's clamping. Each frame allows
  8,192 draw attempts and the backing buffer is capped at 4,194,304 pixels
  (4,096 maximum per dimension). Exceeding the draw budget traps. A
  detached/rebound canvas, bad status or exception stops the mount. A failing
  frame is **not** an atomic paint transaction: previously drawn pixels may
  remain. Destroy is idempotent; an external attempt to destroy a busy stage
  is rejected, and synchronous reentrant UI events are ignored.
- **Boundary:** no filenames, network calls, selectors, images/URLs, raw
  context/node references or arbitrary HTML are supplied to Wasm. Use trusted
  modules and markup; limits on draw calls do not limit arbitrary Wasm CPU
  time. A host-supplied module URL must be same-origin HTTP(S), redirects are
  refused, and bytes or a compiled Module can be supplied instead.

## Evidence and limits

The shipped kernel is **1,254 bytes**. The entire self-contained page,
including UI adapter, styling and Wasm, is **38,409 bytes**. Tests run the
shipped CLI on named source, packed AST and a separate linked render module,
preserve legacy binaries, exercise scopes, draw bounds, clock restart,
resize, pointer cancellation, duplicate mounts, reentry, status/trap cleanup
and claim release.

In real Chromium, four runs (served/offline × desktop/390 px touch viewport)
matched all eight complete pixel-buffer SHA-256 snapshots per run against a
separately written JS app with the same stage adapter. These cover drawing,
control changes, pointer input, pause/resume, reduced motion and resize.
Separate native-RAF checks observed moving, stopped and resumed frames on
both layouts. No unexpected network requests. This is emulation, not an
Android phone, Safari, Firefox or GPU frame-rate measurement.

On this setup the warmed 12-thread, 360×184 fixture took **0.425 ms Cicada vs
0.350 ms JavaScript** per frame submission (median of 20 paired rounds,
four frames each; Cicada faster in five pairs). This counts the callback and
Canvas commands, not display/GPU completion. Faster than the old host does
not mean faster than JavaScript: both use the improved adapter.
A [paired host-cost comparison](web-stage-costs.md) measures the actual
speedup against the old release and tests an independent overlap scene. Using `o200k_base`, authored controller + bootstrap + common binding
markup use **905 tokens Cicada, 856 JavaScript** (controller alone 576/560).
These particular source counts exclude shared runtime/build code and do not
measure model accuracy, billing or edit cost.

See [pixel hashes and timings](../benchmarks/web-stage/verification.json),
[the independent JavaScript implementation](../benchmarks/web-stage/reference.mjs),
and [token breakdown](../benchmarks/web-stage/tokens.json). To repeat, from
the repo root, with Node/Playwright and a Chromium binary available:

```sh
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-stage/verify-browser.cjs
python3 benchmarks/web-stage/tokens.py  # tiktoken, o200k_base
python3 -m unittest discover -s tests -p test_wasm_stage.py -v
```
