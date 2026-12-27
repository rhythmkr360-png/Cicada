# WebAssembly and browser animation

Cicada's experimental WebAssembly target compiles the **checked scalar
language** (and opt-in borrowed numeric arrays) directly into standard Wasm binary instructions. It uses the
existing parser, declarative lowering and checker; it does not translate
the program into JavaScript, use a C compiler, or replace the native
x86-64 compiler. Browsers and Node provide the Wasm execution engine.
No Wasm assembly tool or extra Python package is needed to build.

## First animation

From the repository root:

```sh
python3 examples/browser-animation/build.py
```

Open [standalone.html](../examples/browser-animation/standalone.html) in a
browser. This generated document contains the real compiled Wasm plus the
same reusable Canvas host, can be opened from a local file, and does not
load network resources. It runs an animated orbital particle field;
move the pointer, press to attract particles, pause/play, or resize the
window. A reduced-motion preference starts the page paused.

For development, change [orbits.cicada](../examples/browser-animation/orbits.cicada)
and rerun the build command. The independent hosted-source variant uses
the same binary and reusable JavaScript host:

```sh
python3 cicada.py wasm examples/browser-animation/orbits.cicada \
    --browser --export frame --export ease -o examples/browser-animation/orbits.wasm
python3 -m http.server 8000 --bind 127.0.0.1
```

Then open `http://127.0.0.1:8000/examples/browser-animation/`. Serving
the modular example needs the repository-root-relative host path.
The standalone example does not require a server.

The demo's easing, orbit positions, proximity response, per-particle
color, and draw-call loop are Cicada functions compiled to Wasm. The
host supplies Canvas drawing, animation frame timing, input events,
resize and the explicitly imported sine/cosine functions. There is
no JavaScript duplicate of the animation algorithm.

## Call functions from JavaScript

Create a standalone Cicada file:

```text
:names
@1:ease(x:d)d=x*x*(3.0-2.0*x)
@2:sumTo(n){total:=0;for j in n{total+=j;}^total;}
```

```sh
python3 cicada.py wasm math.cicada -o math.wasm
```

In a JavaScript ES module served from the same site:

```js
const bytes = await (await fetch("./math.wasm")).arrayBuffer();
const { instance } = await WebAssembly.instantiate(bytes);
console.log(instance.exports.ease(0.5));  // 0.5
console.log(instance.exports.sumTo(11n)); // 55n
```

- `i` is Wasm i64. JavaScript arguments and returns use **BigInt**, e.g.
  `11n`, not Number. Integer arithmetic wraps modulo 2^64; signed
  comparisons/division operate on signed i64.
- `d` is Wasm f64, interoperating with JavaScript Number.
- `b` is Wasm i32. Boolean parameters are normalized to 0/1 at function
  entry; results are 0 or 1. Pass 0 or 1 from JavaScript.
- Named-function aliases are export names. Explicit generic variants
  are exported as e.g. `instance.exports["twice.i"]`. Without an alias,
  a declaration `@7` exports `f7` and the implicit entry `@0` exports
  `main`. Repeated `--export NAME` selects only requested functions;
  a numeric selector `--export @7` selects declaration 7 under its
  normal export name. Export a test explicitly using e.g.
  `--export '&3'`; tests are not automatically exported.
- A `.nb` packed standalone scalar input can also be compiled. Source-only
  alias metadata is absent in packed input; its exports use numeric names.
  The Wasm file is an ordinary module, not a packed AST.

A script using `!` imports only the print functions it uses, under
`cicada.host`: `print_i(BigInt)`, `print_d(Number)`,
`print_b(0|1)`. Supply these when instantiating or use the Canvas host
below. Printing is a host operation; the host chooses output formatting.

## Reusable Canvas 2D API

Enable the browser ABI explicitly at build time with `--browser`.
Declare the exact scalar function prototypes you need in Cicada:

```text
:names
@90:clear(red:d,green:d,blue:d,alpha:d)i=extern("cicada.browser","clear")
@91:dot(x:d,y:d,radius:d,red:d,green:d,blue:d,alpha:d)i=extern("cicada.browser","circle")
@1:frame(t:d,dt:d,w:d,h:d,px:d,py:d,down:b)i{
 clear(10.0,15.0,24.0,1.0);
 dot(px,py,6.0+4.0*(t-d(i(t))),110.0,210.0,244.0,0.9);
 ^0;
}
```

Compile the program and export its frame. Import the reusable host from
[web/cicada-canvas.mjs](../web/cicada-canvas.mjs):

```js
import { mountCanvas } from "./cicada-canvas.mjs";
const animation = await mountCanvas(document.querySelector("canvas"), "./app.wasm");
animation.stop();
animation.start();
```

Give the canvas a useful CSS width and height (the host manages its
pixel backing store). The default frame receives `(t, dt, width, height,
pointerX, pointerY, pointerDown)`: elapsed animation seconds, frame
delta seconds, canvas dimensions and pointer coordinates in CSS pixels,
and a boolean press state. Use `frame` option to select another export.
The frame delta is clamped (default 0.05 s), avoiding a large jump
after a long stall. Pause/resume excludes paused time. ResizeObserver
and window resize update the backing pixels with device-pixel ratio
clamped to 3, and coordinates continue to use CSS pixels. The API
provides `start()`, `stop()`, `resize()`, deterministic
`render(time, dt)`, `destroy()`, current `time`, `running`,
`size`, `pointer` and `instance`. Pass `autoStart:false` for a
static initial frame. Call `destroy()` when removing the canvas.
Module bytes, a WebAssembly.Module or a same-origin URL are accepted.

The approved host imports have these exact signatures:

| Symbol | Arguments | Result |
|---|---|---|
| `clear` | red, green, blue, alpha | i |
| `circle` | x, y, radius, red, green, blue, alpha | i |
| `rect` | x, y, width, height, red, green, blue, alpha | i |
| `line` | x1, y1, x2, y2, width, red, green, blue, alpha | i |
| `sin`, `cos` | x | d |
| `atan2` | y, x | d |

All argument types are `d`. Drawing returns 0 on success or -1 for
nonfinite coordinates/colors or invalid radius/dimensions/line width;
RGB is clamped to 0–255, alpha to 0–1. Clear erases the old frame then
fills the requested color. Trigonometry delegates to JavaScript Math; its
last-bit results can vary by platform. The host bridge itself performs
no app-specific animation. There are no browser imports for files,
networking, arbitrary JS evaluation, native libraries or process access.
A source declaration alone cannot grant host access: the target requires
the explicit flag and exact known module/symbol/signature, and normal
native FFI permissions are unchanged.

## Semantics and first-target limits

The scalar backend supports integer/floating/boolean literals, lexical
locals, assignments, conditional/while/counted loops, direct calls
(including recursive and concrete generic functions), explicit casts,
sqrt, comparisons, and short-circuit boolean expressions. Scalar
lowerings such as sum, fold and extrema work when their lowered
instructions are supported. Division truncates toward zero; signed
divide by zero and INT64_MIN/-1 trap, modulo by zero traps, and
INT64_MIN%-1 is 0. f64→i64 truncates toward zero, trapping on NaN,
infinity and out-of-range values. Signed zeros and unordered floating
comparisons retain scalar semantics. Neither target promises identical
NaN payload bits across CPU and browser floating implementations;
Wasm traps surface as WebAssembly.RuntimeError rather than native
process exit 70. Execution recursion/stack limits are engine-dependent.
No automatic instruction budget is implemented: synchronous frame
functions must do bounded work to keep the browser responsive.

With `--web-arrays`, checked functions can borrow typed arrays backed by
persistent module linear memory. See [browser arrays, the photo lab, and
measured results](web-arrays.md). The opt-in [compact v2 target](web-compact.md)
adds byte/u32 integer storage, byte booleans and checked layout specialization.
The experimental [guarded range optimizer](web-ranges.md) improves those
compact kernels without removing checked fallback paths. Wasm-local owned array allocation, records,
runtime syscalls, native FFI, managed strings, threads, WebGPU,
general DOM manipulation and the complete native compiler instruction set are
not yet supported. The [scoped UI target](web-ui.md) supports
number/checkbox controls, literal and numeric output, typed state and
input/change/click handlers without exposing arbitrary DOM or JS access.
You can combine it with [compact typed buffer slots](web-ui-buffers.md) for
event-driven numeric applications or opt-in [bounded UTF-8 text editing](web-ui-text.md).
Canvas is still a separate integration.
These targets reject unsupported forms; they never silently emit JS or
stubbed output. The measurements on individual browser workloads do not
establish a general advantage over JavaScript or a full TypeScript replacement.

## Linked Cicada projects

A Wasm build now accepts a local `.nproj` in addition to standalone source
and packed ASTs. Package hashes, module exports and input boundaries use the
existing [project/lock rules](local-packages.md). Select at least one
application-root `--export`; the compiler checks every linked body before
omitting unreachable functions and host imports. Dependencies are *not*
standalone Wasm exports; expose a root wrapper if needed. The output cannot
overwrite a manifest, lock, application source, module declaration or pinned
dependency used by that build. If a reviewed package changes, run
`python3 cicada.py lock your.nproj --target wasm` to refresh it deliberately.
This does not grant Canvas, UI or buffer permissions to the subsequent build.
Standalone programs keep their original export/ABI behavior.

See the [text package guide](web-text.md) for a build command and a working
Unicode outline reader, and [Frame Budget](web-ui-buffers.md) for a real UI
using both locked text and UI bindings.

## Verification

The [Node/native regression tests](../tests/test_wasm_backend.py) check
actual WebAssembly modules and compare real native output, including
exact scalar loop results, i64 MIN div/rem, float conversion traps,
signed zero, NaN comparisons, boolean normalization, short circuit,
scope-local slot reuse, packed scalar bytes, generic exports, rejected
unsupported input, deterministic demo binary and host behavior.
Run:

```sh
python3 -m unittest discover -s tests -p test_wasm_backend.py
```

An optional [real-browser test](../benchmarks/wasm/verify-browser.cjs)
uses Node and an installed Playwright Chromium. Set `CICADA_CHROMIUM`
to its executable if it is not Playwright's default. The test checks the
offline document and the module served from an ephemeral loopback
server, blocks external requests, compares actual Canvas pixel
fingerprints at different times and pointer presses, tests DPR resize
and verifies pause/resume/cleanup. The [browser receipt](../benchmarks/wasm/browser-verification.json)
records a passing Chromium 156.0.8078.159 run with both deployment modes.
The generated Wasm is 1,090 bytes; the self-contained HTML is 13,417
bytes. These are file sizes and correctness measurements, not performance
benchmarks.

Primary platform references: [WebAssembly Core Specification](https://webassembly.github.io/spec/core/)
and [WebAssembly JavaScript API](https://webassembly.org/getting-started/js-api/).

For dynamic, actionable HTML rows see [bounded keyed lists](web-ui-lists.md).

## Canvas and native HTML controls together

The opt-in [scalar stage target](web-stage.md) runs init, UI events and animation frames in a single instance. Use the optional [ordered drawing transport](web-stage-batch.md) to buffer those same Canvas calls without changing the Cicada source. The original `--browser` Canvas target remains available unchanged. A separate [exact math cache](web-stage-math.md) can reuse repeated per-index browser math without changing the program or approximating its results.
