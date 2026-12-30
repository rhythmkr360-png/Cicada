# Signal Room: live photo scopes

Open [the standalone demo](../examples/web-photo-scopes/standalone.html) from disk, or serve the repository and open `/examples/web-photo-scopes/`. Try moving Exposure: the histogram shows **how many** pixels have each brightness; the waveform shows **where in the image** those levels occur, left to right. Pick Histogram, Waveform, Both or Off. The sample landscape is generated locally; optional JPEG, PNG and WebP files (up to 12 MiB) stay on the device. No camera access, uploads or third-party resources.

The interface uses ordinary HTML, Canvas and JavaScript. Cicada does the pixel counting, not image decoding, exposure, drawing or event scheduling. This is an independent test app, not a change to a live photo editor.

## Exact output in one pass

The [kernel](../examples/web-photo-scopes/scopes.cicada) reads the **graded, composited** RGBA8 preview in row-major order. Encoded brightness (not linear-light radiance) is `(54*R + 183*G + 19*B + 128) >> 8`; the kernel ignores alpha. Histogram bins range from 0 to 255; waveform column `floor(x*columns/width)` uses 256 more bins. A running integer remainder selects the column without a per-pixel divide. The UI uses 128 columns for both normal resolutions or one per source pixel for widths below 128. The plot maps density logarithmically for display only; the counts are integers.

`scope(rgba, bins, width, height, columns, mode)` on the compact v2 ABI uses `u8,u32` storage. A mode is 0=off, 1=histogram, 2=waveform or 3=both. Input length must be exactly `width*height*4`; output length must be `(1+columns)*256`. Dimensions may each be 1–8,192 and columns 1–min(128,width), subject to the host's separate allocation limits. Invalid shape/mode returns −1 **without changing bins**; an invalid ABI descriptor traps before the function runs. Valid calls first clear all bins, then return pixels scanned (or zero in Off). The histogram is at offset zero, followed by column-major waveform counts in ascending brightness. Unsigned 32-bit counts work for a flat white frame with more than 65,535 pixels.

For black, white, red, green / blue, gray 128, yellow, cyan (two rows), the occupied histogram bins are **0, 19, 54, 128, 182, 201, 236 and 255**, each exactly once. Four waveform columns contain respectively (0,19), (255,128), (54,236), (182,201). Independent direct-column reference tests also cover unequal bucket widths, all modes, invalid dimensions and two consecutive flat frames.

The current demo uses the optional [reusable buffer pass](web-buffer-pass.md) to manage resident RGBA input and the counts buffer. The app, not the runtime, decides whether one scope mode can reuse another. The compiled kernel and its raw ABI are unchanged.

## Where the time goes

The original manual-binding benchmark ([source revision](https://github.com/rhythmkr360-png/Cicada/commit/233126b50ad4ecf643c619b8aa22226882cce2df)) used two fresh launches of desktop headless Chromium 156 on one pinned Xeon Platinum 8573C CPU, both scopes enabled. Values are **warmed median milliseconds per update: run 1 / run 2**, lower is better. New passes use the same deterministic synthetic RGBA pattern; all variants clear the outputs and produce exactly the same 33,024 bins, compared per round outside the timer. JavaScript is not charged for copies it does not need.

| Preview | Stage | Cicada, existing compiler | Cicada, checked updates | JavaScript, same loop | JavaScript, row/column lookup |
|---|---|---:|---:|---:|---:|
| 720×405 | Count, input resident | 0.776 / 0.789 | 0.767 / 0.742 | 1.977 / 1.565 | 1.024 / 0.922 |
| 720×405 | CPU pixels → counts, incl. copies | 0.917 / 0.890 | 0.807 / 0.901 | 1.990 / 1.446 | 1.046 / 0.934 |
| 720×405 | Grade + read + count + draw | 5.005 / 5.007 | 5.943 / 5.227 | 5.900 / 6.353 | 5.690 / 5.727 |
| 1280×720 | Count, input resident | 3.329 / 3.005 | 3.081 / 3.221 | 4.756 / 4.754 | 3.725 / 3.750 |
| 1280×720 | CPU pixels → counts, incl. copies | 4.047 / 3.576 | 2.960 / 3.535 | 5.211 / 4.562 | 3.989 / 3.956 |
| 1280×720 | Grade + read + count + draw | 16.377 / 16.160 | 15.818 / 15.105 | 16.537 / 16.922 | 16.055 / 15.922 |

Both Cicada versions use the existing range optimizer. The first JS version uses the same phase-based traversal and handles all modes. The extra tuned JS version moves the mode condition outside the loop for Both and precomputes one exact column offset per x; it does not do a second pass over pixels. Offsets are reused and not charged to hot timings. Both JS versions use native typed-array clearing. The full cycle grades using Canvas brightness, reads a **freshly redrawn** preview, includes Wasm transfers, counts **and submits** both Canvas plots. These are CPU/wall measurements, **not displayed FPS or GPU completion**.

Measured separately, not additive:

| Preview | Canvas pixel read from an already drawn preview | Input copy to Wasm | Counts copy out | Draw both plots |
|---|---:|---:|---:|---:|
| 720×405 | 5.915 / 5.786 | 0.066 / 0.064 | 0.008 / 0.007 | 0.461 / 0.452 |
| 1280×720 | 2.980 / 3.140 | 0.255 / 0.247 | 0.008 / 0.008 | 0.440 / 0.459 |

Canvas scheduling and noise affect these isolated measurements; the small-image readback even measured slower than the large one. Do not subtract independent medians or infer a hardware bandwidth figure. The clear result here is that getting/updating the browser pixels can cost much more than copying them into Wasm: reducing arithmetic alone does not remove that cost.

**Avoid work before tuning it.** The demo schedules only the latest edit for the next animation frame. For the same image, dimensions and exposure it reuses the graded preview, resident pixels and any compatible counts. Switching Both → Histogram → Waveform → Off → Both required **zero further preview redraws or pixel readbacks** on all four entry-point checks. While Off, editing still redraws the visible photo but reads no pixels. A different photo/exposure/size resets availability; a slow earlier file decode cannot replace a newer selection/reset. The full-cycle table measures actual new edits, not these cheap cache hits.

The narrower compiler change has mixed results. At 720×405 it beat the old resident loop in 13/20 paired rounds in each run; at 1280×720 it won 13/20 then 7/20. Even the faster table-based JS comparator took more *counting* time than the candidate in both runs and resolutions, but that does **not** establish a general language or whole-page speed win. In particular, the smaller full cycle changed order between runs against table JS. An unrelated 300,001-entry category tally went 0.153 → 0.149 ms then 0.156 → 0.151 ms (15/20 and 14/20 paired wins; JS 0.270 then 0.129 ms). Keep the flag **opt-in**.

## General checked counter lowering

`--web-opt-updates` requires `--web-compact`. It is independent of `--web-opt-ranges`. For a statically known u8/u32 array, `a[k]=a[k]+N` or `a[k]=a[k]-N` can reuse one checked address when both indices are the **same local or integer literal** and N is a positive, representable integer literal. The emitted code retains the index check (unless separately proven), checks unsigned overflow **or underflow before writing**, and never assumes a counter started at zero. Prior successful stores stay visible if a later store traps. In particular, 255+1 in u8 and 4,294,967,295+1 in u32 still trap. Unsupported storage, dynamic layouts, different buffers/indices, computed indices with effects, and other RHS expressions follow the normal path. No special histogram function, source keyword, or browser ABI was added.

The output contains a `cicada.web-updates.v1` custom section with an ASCII count **only when** the compiler actually emits such sites: this kernel has four emitted sites (two assignments in guarded/fallback paths). A nonmatching module stays byte-identical with the flag on or off. The shipped module has no JS imports and is 2,056 bytes versus 2,114 without the new option. The host still makes one checked call per analysis, not per pixel.

## Space and source size

| Preview | RGBA8 input | Histogram + waveform | Logical data | Current Wasm linear memory |
|---|---:|---:|---:|---:|
| 720×405 | 1,166,400 B | 132,096 B | 1,298,496 B | 1,310,720 B |
| 1280×720 | 3,686,400 B | 132,096 B | 3,818,496 B | 3,866,624 B |

Linear memory is per newly mounted instance at this resolution; it does not include JS arrays, decoder, Canvas backing stores or browser memory. The matching JS needs the same logical input/output; the tuned comparator also stores 2,880 / 5,120 bytes of x offsets.

Original manual bindings, `o200k_base`, including authored comments: Cicada kernel **308** vs matching JavaScript **236**; page scripts including shared UI logic and app-specific glue **1,481** vs **1,367**. Together **1,789 vs 1,603** (~12% more for the Cicada variant). Full page + kernel 3,586 vs 3,400; counting all shared runtime sources too, 5,788 vs 3,774. That offline HTML was 21,562 bytes versus a generated 12,178-byte matched JS twin. The [current binding comparison](web-buffer-pass.md) measures 1,687 app-logic tokens and a 25,644-byte offline HTML with the adapter. The matched JS twin is unchanged. These are source-token/byte counts, not model comprehension, billing or correctness measures.

## Reproduce

From the repository root:

```sh
python3 examples/web-photo-scopes/build.py
python3 -m unittest discover -s tests -p test_web_photo_scopes.py
python3 -m http.server 8000 --bind 127.0.0.1
# Open http://127.0.0.1:8000/examples/web-photo-scopes/ or local standalone.html
```

With Node, a locally available Playwright/Chromium installation, and optionally Python tiktoken for the footprint:

```sh
export CICADA_CHROMIUM=/path/to/chromium
node benchmarks/web-photo-scopes/entry.cjs > entry.json
node benchmarks/web-photo-scopes/compare.cjs > primary.json
node benchmarks/web-photo-scopes/compare.cjs > repeat.json
python3 benchmarks/web-photo-scopes/footprint.py
python3 benchmarks/web-photo-scopes/footprint.py --html > js-demo.html
```

Each timed block has 12 warm-up rounds; job order is shuffled in each round. Resident: 20×3; with copies: 20×2; isolated transfers/readback/drawing: 20×2; complete graded cycle: 16×1. The independent category tally uses 20×8. Raw samples, hashes, budgets and settings: [primary run](../benchmarks/web-photo-scopes/primary.json), [second launch](../benchmarks/web-photo-scopes/repeat.json), [source footprint](../benchmarks/web-photo-scopes/footprint.json), [browser checks](../benchmarks/web-photo-scopes/entry-verification.json).

The actual served and offline Cicada entries passed in desktop and 390×844 touch layouts with no unexpected network requests, plus a real matched plain-JS desktop run. Tests drove exposure, dimension changes, local PNG import, stale-decode/reset recovery, an invalid file, scope visibility and rapid edits, and checked rendered bins independently. Native/packed parity, raw Wasm shape/type/alias/trap behavior, overflow boundaries and deterministic rebuilding are covered separately. Physical phones, Safari and Firefox were not tested.
