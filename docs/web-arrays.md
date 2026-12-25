# Browser arrays: one call for a whole batch

The opt-in `--web-arrays` target lets ordinary checked Cicada functions
borrow **I** (signed 64-bit integer), **D** (binary64), and **B** (boolean)
arrays from browser JavaScript. Data lives in the module instance's own
standard WebAssembly linear memory. `l(a)`, reads, indexed writes, scalar
queries and calls between Cicada functions run **inside Wasm**. The compiler
does not translate the algorithm into JavaScript or call JS per element.

## Use it

```text
:names
@1:gain(a:D,factor:d)d{
 for j in l(a){a[j]=a[j]*factor;}
 ^sum of a;
}
```

```sh
python3 cicada.py wasm gain.cicada --web-arrays --export gain -o gain.wasm
```

On a same-origin page, import the zero-dependency
[bridge](../web/cicada-arrays.mjs):

```js
import {openWebArrays} from "./cicada-arrays.mjs";

const app = await openWebArrays("./gain.wasm");
const levels = app.allocate("D", 3);
try {
  levels.write(Float64Array.of(2, 7, -3));
  console.log(app.run("gain", levels, 2));                // 12
  console.log(levels.readInto(new Float64Array(3)));     // [4, 14, -6]
} finally {
  levels.close();
}
```

Use one allocation across many calls or animation frames. Copy input **once**
when it changes, call the algorithm, and read back only what the UI needs.
`openWebArrays` also accepts bytes or a compiled `WebAssembly.Module`. An
optional second argument supplies already-authorized imports (e.g. print
callbacks). `--browser` is still separately required for the existing
Canvas import list; this flag does not enable native FFI or other host access.
Standalone source and packed `.nb` both work; packed exports use numeric
names. Programs that never declare an array still emit the original scalar
binary, even with the new flag.

| Cicada argument | Bridge representation |
|---|---|
| `i`, `d`, `b` | Signed i64-range BigInt, Number, boolean (or 0/1) |
| `I` | Buffer created as `app.allocate("I", n)`; transfer with BigInt64Array |
| `D` | Buffer created as `app.allocate("D", n)`; transfer with Float64Array |
| `B` | Buffer created as `app.allocate("B", n)`; transfer with Uint8Array containing 0 or 1 |

`write` and `readInto` transfer exactly one whole buffer. The latter returns
its destination. A scalar result is a BigInt (`i`), Number (`d`) or boolean
(`b`). A type mismatch, unknown export, wrong length or closed/foreign-owner
buffer is rejected instead of coerced. Released space is coalesced and
reused, zeroed on the next allocation. Growth does not invalidate the
bridge objects because they do not expose permanent typed-array views.
The bridge currently requires a little-endian JS host. No special HTTP
headers, shared memory, worker, browser plugin, GPU or C toolchain is needed.

## What is checked, and where

- Checked ownership already treats typed function parameters as **loans**.
  Cicada cannot release, rebind, move or return a borrowed array; the JS
  caller owns its lifetime. No mutable repeated borrow at an internal call.
- Array descriptors are i64 values internally: upper 32 bits = element count,
  lower 32 bits = aligned byte offset. I/D/B each occupy **eight bytes** in
  this ABI. Integers and floats use their direct representations; boolean
  writes use 0/1 words, reads normalize nonzero. No metadata is writable
  through ordinary Cicada indexing. Negative or out-of-range i64 indices
  trap before truncation to wasm32. Store reference, index and RHS evaluate
  once left-to-right before the bounds-checked write, matching native.
- The module validates every externally callable entry's spans for 8-byte
  alignment, a maximum of 8,388,608 elements (64 MiB), and current linear
  memory bounds using wide arithmetic. An export allows up to 64 array
  parameters. Overlap is rejected if either array is written, including
  writes through another Cicada function. Overlapping read-only ranges and
  empty ranges are allowed. Guard failure occurs before the user body.
- The module has its own non-shared memory with one initial 64 KiB page and a
  256 MiB growth ceiling; allocation can fail earlier. The host bridge binds
  a specific buffer's type and lifetime to one instance; it prevents
  reentrant use/release while `run` is executing. A Wasm trap leaves the
  bridge usable but **does not undo earlier writes**.
- For custom hosts, the exported memory is named `cicada.memory`. The
  `cicada.web-arrays.v1` custom section contains JSON rows
  `[exportName, parameterTypes, scalarResultType]`. Direct low-level JS callers
  have access to their **own** raw bytes: they must track ownership, type
  and release themselves. Span checks are not an isolation boundary between
  a module and a host that deliberately edits the module's memory. Prefer
  the bridge. There is no runtime file/network capability in the array ABI.

The optional [compact v2 ABI](web-compact.md) now adds byte and u32 storage
without changing the v1 target. These are separate, explicit representations.

This release does **not** add Wasm-local constructors/owned arrays, records,
first-class UTF-8 strings, byte-packed pixel types, arbitrary DOM manipulation,
project/package linking, threads or GPU support. JavaScript still connects
controls, loading and paint. This is not a complete TypeScript substitute.

## Try a real web tool

```sh
python3 examples/web-photo/build.py
```

Open [Light Table, offline](../examples/web-photo/standalone.html) in a real
browser. It contains the **792-byte** compiled [Cicada kernel](../examples/web-photo/grade.cicada).
Adjust exposure and contrast, switch to the original, reset, or open a local
JPEG, PNG or WebP (up to 12 MiB, scaled to at most 512 pixels on its longer
side). The lab is a thumbnail demonstration, not a full-resolution photo
editor. No photo leaves the browser; the self-contained file makes no network
requests. Browser file previewers that block scripts cannot run Wasm; use an
HTTPS page in a browser or an opened local HTML file. To serve the modular
example, run `python3 -m http.server 8000 --bind 127.0.0.1` in the repository
root and open `http://127.0.0.1:8000/examples/web-photo/`.

Cicada owns the complete grading algorithm **and** 32-bin brightness
histogram. One `grade` call edits all RGB channels; the demo Wasm imports
**zero** JS functions. The HTML handles image loading, form events and
display. This separation lets the same source run on native Linux or in
the browser.

## Measured results, not an overall language ranking

On a **92,160-pixel** thumbnail, in one desktop Chromium 156 session, median
warm time per filter operation over 22 randomized-order rounds of six edits:

| Implementation | Median ms |
|---|---:|
| Cicada/Wasm, inputs and outputs retained in linear memory | 1.61 |
| JavaScript, matching Float64 pixels and BigInt64 histogram | 3.41 |
| JavaScript, byte pixels and Uint32 histogram | **1.29** |
| Cicada/Wasm, plus copying source in and result/histogram back into JS each edit | 1.92 |

The narrower JavaScript implementation is a fair option for this photo task
and **was faster**. This is a scalar bounded-array foundation, not a claim
that Wasm, Cicada or JS is generally faster. All outputs were compared each
round. Numbers exclude image decoding, UI drawing, startup and compilation;
they are not FPS or phone hardware timings. The v1 format deliberately uses eight-byte elements, even for booleans.
The separate [compact ABI](web-compact.md) includes that direct comparison.

[Regression tests](../tests/test_wasm_arrays.py) compare native/Node Wasm
and packed output across four edits, release/reuse, raw bounds, read/write
aliasing, store evaluation order, numeric edge cases, memory growth, and
rejected ownership. [Real browser verification](../benchmarks/web-arrays/verify-browser.cjs)
checks served and self-contained modes at desktop and phone dimensions (touch
emulation), actual Canvas output against JS for all **276,480 RGB components**
per edited sample, all 32 histogram bars, keyboard and pointer interaction,
before/after/reset, resizing a local 800×400 test PNG to 512×256, error state,
and no unexpected network requests. Physical Android/iOS and Safari/Firefox
were **not** measured. [Raw receipt](../benchmarks/web-arrays/verification.json).

```sh
python3 -m unittest discover -s tests -p 'test_wasm*.py'
# With Playwright and Chromium available:
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-arrays/verify-browser.cjs
```
