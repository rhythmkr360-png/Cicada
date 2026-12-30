# Reusable typed buffers for a browser pass

A photo editor should not have to know where Wasm keeps its histogram. A sensor tool should not have to reallocate a trace every time the gain changes. [Signal Room](../examples/web-photo-scopes/standalone.html) and [Signal Bench](../examples/web-sensor-pass/standalone.html) now use the same small, optional JavaScript API for both jobs. Open either standalone page from disk, or serve the repository and open the corresponding example directory.

**What changed:** the adapter owns the compact input and output buffers, stages changed inputs, resizes outputs when necessary, calls the export, and copies its results back. There is no new Cicada syntax, ABI, compiler flag or privileged browser API. Ordinary HTML, browser input, Canvas, presentation and the decision to skip work still belong to the application. The photo module is byte-identical (2,056 bytes). Signal Bench uses the [existing sensor-calibration code](../benchmarks/web-ranges/signal.cicada); its module is 1,479 bytes. Neither module imports JavaScript.

## Use it

```js
import {openBufferPass} from "./web/cicada-pass.mjs";

const sensor = await openBufferPass("./sensor.wasm", "condition", ["f64"], ["u32"]);
const samples = Float64Array.of(-2.25, 0.5, 1.5, 70000);
try {
  sensor.input(0, samples, () => samples);
  const [total, values] = sensor.update([samples.length], [1.0, 0.0]);
  // total === 65538n; values = Uint32Array [0, 1, 2, 65535].
  // Reuse the resident input but change the scalar gain:
  const [nextTotal, nextValues] = sensor.run([samples.length], [2.0, 0.0]);
  // run() makes independent output copies. It does not change 'values'.
} finally {
  sensor.close();
}
```

- **Contract:** `openBufferPass(source, exportName, inputLayouts, outputLayouts, imports = {})` uses the existing [compact v2 host](web-compact.md). Pass a same-origin module URL, Wasm bytes or a compiled module. At least one input and one output, up to 16 array slots total. The export receives **input arrays first, output arrays next, then scalar arguments**. Layout and signature mismatches are rejected by the checked runtime when called. Interleaved scalar/array arguments, deliberate in-place algorithms and direct lifetime control can use the existing lower-level API instead. This is for trusted modules and JavaScript, not a malicious-code sandbox.
- **Inputs:** `input(slot, revision, read)` takes a synchronous producer of a matching, local, non-shared typed array. New revisions copy only the view’s logical elements (including subarray offsets). `u8` additionally accepts Canvas’s `Uint8ClampedArray` without a separate conversion pass; `bool` requires bytes of 0 or 1. Detached and wrong-type inputs are rejected. A failed read, validation or replacement does not commit the key: the previous valid input is usable and the new read can be retried.
- **Revision ownership:** the same key (`Object.is`) explicitly means *keep the current Wasm input*. Editing a JS array in place requires a new revision if it needs uploading. If your kernel changes its input, the resident copy contains those changes; no purity assumption is made. Signal Room keys on its rendered preview revision (source, width, height and exposure), not pixel address or mode. Signal Bench replaces its data object when a trace changes and keeps it when only gain or offset changes.
- **Outputs:** `run(outputLengths, scalars = [], expected?)` returns `[scalarResult, ...typedSnapshots]`. Each snapshot owns independent JS storage. `update(...)` has the same call and result shape but reuses the backing stores of previous live outputs when sizes match. A previous same-size live view can change on the next successful update; use `run()` or make a copy for undo/history. Transferring a live result detaches only its JS buffer: the next update creates a replacement. Neither option returns Wasm memory, a raw descriptor, or a transferable loan.
- **Checks:** JS i64 scalars remain BigInt, f64 Number; the adapter does not coerce them. If supplied, `expected` must exactly match the ordinary scalar return value (`Object.is`); a mismatch throws before publishing output. Traps and mismatches leave previous live JS output bytes alone but **do not roll back the kernel's prior stores**. Results are never cached implicitly. The caller can check ordinary error returns itself instead of supplying an expectation.
- **Capacity:** each loan is limited to 64 MiB inside a bounded 256 MiB arena. Replacements are acquired before old loans are released, so transient space can include both shapes. A failed group of fresh output allocations is released without replacing the old loans. Once replacement succeeds, calling the kernel is not transactional. For near-limit resizes, close/reopen if you can discard state. Source copies, JS snapshots and browser surfaces require separate memory. A closed instance rejects further work, repeated close is harmless, and reentrant calls during an input reader or kernel call are rejected.

Here is the whole transfer/call site in Signal Room, inside the app’s existing “need these counts” condition:

```js
pass.input(0, last, () => ctx.getImageData(0,0,w,h).data);
[, counts] = pass.update([(cols+1)*256], [w,h,cols,mode].map(BigInt), BigInt(w*h));
```

Only Signal Room knows that a Both result already contains either individual scope. A size, source or exposure change invalidates that result; switching scope visibility does not redraw the photo or reread pixels. No photo-specific operation was added to the host.

## Does it save tokens?

`o200k_base`, including authored comments, same controls and same outputs. **App logic** is the page module script plus its active calculation source. Generated HTML/Wasm, build scripts and the shared host are not counted in that row. **Cold sources** count the complete page, kernel file, and all runtime dependencies, with each file counted once per app.

| Workload | Manual Cicada bindings | Buffer pass | Plain JS |
|---|---:|---:|---:|
| Signal Room, app logic | 1,789 | **1,687** | 1,603 |
| Signal Bench, app logic | 986 | **908** | 772 |
| Signal Room, cold sources | 5,788 | 6,836 | 3,774 |
| Signal Bench, cold sources | 4,125 | 5,197 | 2,029 |
| Both apps, cold sources with shared files counted once | 8,085 | 9,055 | 5,803 |
| Signal Room, offline HTML bytes | 21,562 | 25,644 | 12,178 |
| Signal Bench, offline HTML bytes | 15,865 | 20,000 | 6,538 |

The adapter removes **102 and 78 app tokens** (5.7% and 7.9%). Signal Room’s browser script alone went from 1,481 to 1,379 vs 1,367 for plain JS; its kernel remains 308 vs 236. Its former 12% total gap to JS falls to about 5%, not zero. Signal Bench still takes about 18% more app tokens than handwritten JS. Its active Cicada calibration definitions are 127 tokens; the cold comparison counts the entire existing 181-token source file including an unused averaging example. The photo JS twin is byte-identical to the original offline comparator.

Sharing does not make new code free: the opt-in adapter itself costs 1,150 source tokens in addition to the existing 1,828-token compact host. Across these two applications, 180 fewer app tokens do **not** offset that extra cost in a from-scratch codebase. Reuse helps most when the host is already present and an author or model is changing an individual app. These counts do not measure billed tokens, first-try correctness or model understanding. [Raw footprint and method](../benchmarks/web-buffer-pass/footprint.json).

## Does it change performance?

Two independent launches of desktop headless Chromium 156, pinned to one Xeon Platinum 8573C logical CPU. Warm median milliseconds (run 1 / run 2; lower is better). Same compiled kernel in both Cicada columns. For each job the check compares **every** output entry and the scalar against JS after the timed round. Manual Cicada, pass and JS all reuse output storage here. The JS photo comparison uses a precomputed x → waveform-column offset and a branch-free Both path, not a deliberately slow baseline.

| Workload / included work | Manual Cicada | Buffer pass | JS |
|---|---:|---:|---:|
| 1280×720 photo, resident input → JS counts | 3.179 / 3.204 | 3.305 / 3.215 | 3.776 / 3.606 |
| Same photo, new input transfer + counts | 3.378 / 3.509 | 3.670 / 3.519 | 3.629 / 3.945 |
| Same photo, grade + canvas read + count + submit plots | 16.890 / 17.013 | 17.425 / 17.263 | 20.608 / 19.963 |
| 32,768 sensor readings, resident → JS output | 0.077 / 0.074 | 0.072 / 0.083 | 0.152 / 0.140 |
| Same trace, new input transfer + output | 0.077 / 0.075 | 0.094 / 0.079 | 0.122 / 0.141 |

This adapter is a source-size improvement, **not a faster compiler**. The complete photo path took ~1.5–3.2% more time than manual bindings here. With fresh sensor input, the extra wall time was about 0.005–0.018 ms. The relative ordering vs tuned JS changed between runs for the photo fresh-input-only case. The complete photo path was faster than this JS version on this particular synthetic photo fixture; neither it nor the historical [different fixture](web-photo-scopes.md) establishes a general frame-rate advantage. Canvas numbers end at CPU submission, not GPU completion or display.

An isolated copy of 132,096 bytes of photo counts into an existing JS buffer took ~0.003 ms in each run; copying to a **new** typed destination took 0.074 / 0.447 ms. For the 131,072-byte sensor output the corresponding values were 0.003 / 0.003 vs 0.059 / 0.059 ms. Allocation/GC noise makes these volatile; the difference is why the live apps call `update`, not `run`. [Primary raw samples](../benchmarks/web-buffer-pass/primary.json) · [Repeat](../benchmarks/web-buffer-pass/repeat.json).

## Verification and reproduction

```sh
python3 examples/web-photo-scopes/build.py
python3 examples/web-sensor-pass/build.py
python3 -m unittest discover -s tests -p test_web_buffer_pass.py -v
python3 -m unittest discover -s tests -p test_web_photo_scopes.py -v
# For served entry: python3 -m http.server --bind 127.0.0.1 8000
# With locally installed Node Playwright, Chromium, and Python tiktoken:
export CICADA_CHROMIUM=/path/to/chromium
node benchmarks/web-photo-scopes/entry.cjs
node benchmarks/web-buffer-pass/entry.cjs
node benchmarks/web-buffer-pass/compare.cjs
python3 benchmarks/web-buffer-pass/footprint.py
```

The [photo](../benchmarks/web-buffer-pass/photo-entry.json) and [sensor](../benchmarks/web-buffer-pass/sensor-entry.json) entry tests exercise each actual served and offline demo at desktop and 390×844 touch-layout sizes. The photo test checks its independent pixel/bin oracle, local image import, stale decode, rapid changes, mode cache and unchanged JS twin. The sensor test checks range/mean, first readings and all 23,040 chart alpha pixels against an independent oracle on presets, slider edits, same-length replacement and custom fractional/clipped inputs. Invalid input does not replace the last valid trace. Its matched manual-Wasm and plain-JS offline twins are also exercised. No unexpected network requests. Physical phones, Firefox and Safari were not tested.

Unit tests drive the real compact ABI in Node, including two inputs/two outputs, mixed widths, subviews, isolated mounts, changed/same revisions, invalid/detached data, failed reads, staged allocation failure, reentrancy rejection, zero length, trap prefix effects and result mismatches. Stable, reused, transferred and resized JS outputs are checked independently. CI rebuilds both offline pages deterministically.
