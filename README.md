# Cicada — Star Thought compiler

**An experimental native programming language designed for code that AI can read, edit and verify.**

Cicada's goal is fewer tokens per **correct** edit, without giving up native execution. It combines compact readable source and a canonical binary AST with a compiler that emits real machine instructions. Star Thought is the compiler; Cicada is the language.

Cicada is currently **v0.7, an experimental prototype**. It is not a drop-in replacement for Rust, Python, JavaScript or TypeScript.

## Get started

Clone or download this repository and use Python 3.12+. The direct optimizing compiler uses Python's standard library, not an external C compiler, assembler, or LLVM. Its main executable target is x86-64 Linux; scalar Windows x64 and a restricted WebAssembly target are also available.

```sh
git clone https://github.com/rhythmkr360-png/Cicada.git
cd Cicada
python3 cicada.py --version
python3 cicada.py run examples/hello.cicada --ownership checked
```

The program prints `16`. On Windows, use `py -3` in place of `python3`.

A small Cicada program:

```text
:names
@1:square(value:i)i=value*value
!square(4);
```

Or a top-level script without a function wrapper or header:

```text
for j in 5{!j;}
```

Named functions retain stable numeric IDs, so a tool can target a declaration without depending on its position. Typed arrays, loops, ordered reducers, and ownership checks support more substantial programs, such as the [readings](examples/readings.cicada) and [array pipeline](examples/array-pipeline.cicada) examples.

### Build and pack

```sh
python3 cicada.py build examples/hello.cicada --ownership checked -O3 -o hello
./hello
python3 cicada.py pack examples/hello.cicada --ownership checked -o hello.nb
python3 cicada.py run hello.nb --ownership checked
python3 cicada.py --help
```

`.cicada` is the source extension; compact `.nb` files encode the program's AST, not compressed source text. Existing `.nr` source, NRL1 packed files, stable IDs, local project/package locks and the legacy `niral.py` CLI remain compatible. See [naming and compatibility](docs/cicada.md).

## What makes Cicada different?

- **AI-aware source and tooling.** Stable function IDs, named aliases, compact syntax, scoped declarations, contextual retrieval, exact snapshot-bound patches and explicit fallback help a tool work on a smaller part of a program. These reduce some measured source or context sizes; actual model success and token billing are different metrics.
- **Native code.** The optimizing compiler writes x86-64 machine-code bytes directly into Linux ELF64 or Windows PE32+ files. Checked runtime operations, scalar arithmetic, register scheduling, vectorized loops and CPU parallel paths have exact differential tests. The optional C backend is a reference, not the default execution engine.
- **Reusable language foundations.** [Typed arrays and records](docs/typed-aggregates.md), opt-in [checked ownership](docs/checked-ownership.md), [generic functions](docs/generic-functions.md), [local modules and pinned packages](docs/local-packages.md), and a [standard library](docs/stdlib-v02.md) are implemented and tested. [Allocation-free vector values](docs/vector-values.md) provide concise geometry arithmetic, flattened parameters and bounded local vector-return helpers.
- **Native self-hosting subset.** The [Stage 1 compiler](docs/self-host-v07.md), itself written in Cicada, can rebuild its shipped Linux executable byte-for-byte from source and packed AST. The full optimizing compiler still runs in Python; Stage 1 is not yet a replacement for all frontend features.
- **Experimental browser target.** The [WebAssembly backend](docs/wasm.md) emits checked scalar Wasm, with a Canvas 2D interface and [borrowed numeric arrays](docs/web-arrays.md) for batch processing. It does not translate Cicada into JavaScript.

## Try AI-oriented editing

```sh
python3 cicada.py ai-context packages/sequence.nproj --ownership checked
python3 cicada.py ai-context packages/sequence.nproj --ownership checked \
  --target app.@0 --mode focused --json --model-payload
```

The command returns a local, source-backed context packet. It does not call an AI service. The host can retain exact machine provenance outside the model text, then validate a patch against the snapshot. See [AI context](docs/ai-context.md), [fragment patches](docs/fragment-patches.md), [literal edits](docs/literal-context.md), and [measured editing context](docs/cross-language-ai-editing.md).

## Browser animation

```sh
python3 examples/browser-animation/build.py
```

Open [examples/browser-animation/standalone.html](examples/browser-animation/standalone.html) locally in a browser. It contains the real compiled Wasm and reusable Canvas host, with no external network resources. The animation's easing, orbit calculations and drawing loop are implemented in Cicada; JavaScript supplies the browser API.

For a served development version, run `python3 -m http.server 8000 --bind 127.0.0.1` from the repository root and open `http://127.0.0.1:8000/examples/browser-animation/`. To build your own exported scalar functions, see `python3 cicada.py wasm --help` and the [Wasm guide](docs/wasm.md).

### Process browser data in Cicada

`python3 examples/web-photo/build.py` builds [Light Table](examples/web-photo/standalone.html),
an offline photo lab. Its 792-byte Wasm kernel adjusts exposure/contrast and
computes a brightness histogram in one call. Open a local photo or try the
sample; nothing is uploaded. The [browser array guide](docs/web-arrays.md)
shows how to call ordinary checked Cicada functions on typed arrays, with
native/JS correctness checks and timing against both matching-type and
byte-optimized JavaScript.

The [compact browser target](docs/web-compact.md) reduces the photo kernel’s
RGB/histogram storage from 4.42 MB to 0.55 MB (87.5% smaller) with the same
output. It preserves v1 and offers checked u8/u32 arrays. The opt-in
[guarded range optimizer](docs/web-ranges.md) reduced the compact photo kernel
from 2.208 ms to 0.975 ms versus 1.225 ms for byte JavaScript in a matched
desktop-browser test; performance is workload-specific. Try [the compact
photo lab](examples/web-photo-compact/standalone.html).

[Signal Room](examples/web-photo-scopes/standalone.html) shows a live histogram (how many pixels at each brightness) and waveform (where they are in the photo). Both update from one Cicada pass. At 1280×720 the count took 3.08–3.22 ms versus 3.72–3.75 ms for tuned JavaScript in two desktop-browser runs; a complete graded update was much closer. [Methods, compiler option and results](docs/web-photo-scopes.md).

For browser code that keeps typed inputs resident between edits, the opt-in
[buffer pass](docs/web-buffer-pass.md) owns allocation, resizing and checked
copies. It cut Signal Room’s app logic from 1,789 to 1,687 source tokens; the
plain JavaScript version is still shorter (1,603). Try the same adapter on
signed and fractional sensor readings in [Signal Bench](examples/web-sensor-pass/standalone.html).

### Build an interactive web UI

The [scoped UI target](docs/web-ui.md) adds native HTML control bindings,
event handlers, literal/decimal output and typed per-instance state, with
an optional standard UI prelude. Try [Fair Share](examples/web-bill/standalone.html)
by running `python3 examples/web-bill/build.py` and opening the HTML in a
browser. Its 1,229-byte compiled controller performs all bill calculation,
validation, tip restoration and exact paise distribution in Cicada. The
measured controller source uses
635 o200k tokens versus 630 for a matched JS reference (roughly equal).

Use [UI with persistent data buffers](docs/web-ui-buffers.md) to let controls
and batch calculations share one Wasm module. [Frame Budget](examples/web-frame-budget/standalone.html)
opens a local frame-time file, separates rounded near-deadline frames from
clearly slow ones, and recalculates as you change the target FPS. The parser,
analysis and event controller are all Cicada. Its [reusable text package](docs/web-text.md)
also powers an independent Unicode outline cleaner on CPU and in Wasm. Download and open the standalone HTML in a browser or run
`python3 -m http.server 8000 --bind 127.0.0.1` and visit
`http://127.0.0.1:8000/examples/web-frame-budget/` from the repository root.

[Plain Outline](examples/web-outline/standalone.html) extends the same
checked UI bridge to live UTF-8 input and output. It cleans heading and
quote prefixes locally while you type, including multilingual text.
[Build and use text bindings](docs/web-ui-text.md); legacy Wasm binaries
and UI signatures are unchanged.

[Reading Queue](examples/web-reading-queue/standalone.html) shows the next
step: Cicada filters, pins and removes real HTML rows by stable ID. The
[optional keyed-list binding](docs/web-ui-lists.md) preserves keyboard
focus when a row moves. The concise declaration form cuts repetitive
authoring metadata, while exact byte caching and minimum-move reconciliation
speed up repeated list updates. No framework, server or network is needed
for the downloaded demo.

### Draw and handle controls in one instance

[Light Loom](examples/web-light-loom/standalone.html) lets you adjust the number
and speed of woven threads, pause them, or bend them with a pointer. The
[scoped Canvas + UI target](docs/web-stage.md) puts these interactions and
the drawing loop in one 1,254-byte Wasm module. A reusable browser adapter
handles frame timing, resize and reduced motion without app-specific JS animation
code. Download the standalone page to try it offline. The [measured drawing
update](docs/web-stage-costs.md) cut the default animation’s CPU submission
time by about 37–39% against the previous host without changing its Wasm or pixels.
An [optional ordered drawing buffer](docs/web-stage-batch.md) reduces 589
individual draw imports to one replay for the same default frame. It reduced
submission time on the denser Loom scenes, but not on the small or mixed-shape
scenes; the scalar path remains the default. [Try the batch edition](examples/web-light-loom/batch.html).
The optional [exact math cache](docs/web-stage-math.md) reuses the repeated
column angles: 1,176 math calls per warm frame instead of 1,764 at 12 threads,
with identical pixels. This does not make all animations faster.

## Native 3D graphics

The [3D graphics foundation](docs/graphics-scene.md) combines reusable
geometry and CPU rasterization packages. It includes an actual depth-tested
indexed-mesh example authored in Cicada.

```sh
python3 examples/graphics-scene/render.py /tmp/cicada-box.ppm
```

This is not a full game engine or a physical GPU performance claim.

The experimental [Vulkan mesh scene](docs/vulkan-mesh-scene.md) also
compiles Cicada vertex and fragment functions into validated SPIR-V and
renders the same geometry with an explicitly selected Vulkan adapter.

The [Vulkan material scene](docs/vulkan-material-scene.md) extends that
pipeline with texture sampling, lighting and multiple indexed draws.

The [portable compute ray tracer](docs/gpu-raytrace.md) uses authored
Cicada image kernels for sphere intersections, cast shadows and reflected
rays, without requiring dedicated hardware ray-tracing instructions.

The [triangle BVH acceleration path](docs/gpu-bvh.md) combines native
geometry hierarchy construction with guarded data-dependent Vulkan
compute traversal, producing the same image with fewer triangle tests.

The [reflective white-room example](docs/reflective-room.md) traces four
reflection bounces and includes an exact native C++ comparison.

## Benchmarks: measured, not universal

A matched repeated integer audit computes five exact statistics over 256 rounds of 1,024 readings. The three implementations were built and timed on the same host with randomized interleaving. Output was checked on every run.

| Implementation | Source tokens (o200k / cl100k) | Median elapsed (two pinned CPUs) |
|---|---:|---:|
| Cicada, Star Thought -O3 | **160 / 158** | **1.552–1.667 ms** |
| Rust, opt-level 3 | 240 / 238 | 1.915–2.045 ms |
| LLMLang v2.0.3, -O3 | 351 / 351 | 2.134–2.213 ms |

An exact general constant-division optimization also cut an independent 587,776-pixel image-dither workload from 4.31–4.47 ms to 3.57–3.75 ms on the same run. Some other workloads favor Rust or C/C++, especially tuned code, and Python can be cheaper in source or whole-context tokens. These are workload-specific native and tokenizer observations, not a claim that Cicada is universally fastest or cheapest for AI.

- [Full audit sources, methodology, timings and checks](docs/bounded-reciprocals.md)
- [Standalone public reproduction instructions](docs/benchmark-repro.md)
- [3D benchmarks](docs/benchmark-3d.md), [CPU neural inference](docs/independent-dot-rows.md), [training step](docs/checked-array-streams.md), [Vulkan kernels](docs/vulkan-kernels.md)
- [Native floating-point register allocation](docs/extra-fp-registers.md) · [Persistent SSE2 local lanes](docs/local-lane-simd.md) · [Private floating-point ABI repair](docs/private-fp-preservation.md) · [Proved fresh-buffer initialization](docs/fresh-buffer-stores.md) · [Guarded fixed-buffer regions](docs/fixed-buffer-regions.md) · [Local vector-return helpers](docs/vector-return-helpers.md) · [Small index-dependent loops](docs/small-select-loops.md) · [Integer affine sharing](docs/affine-bases.md) · [Shared bounds checks for record fields](docs/cached-field-spans.md) · [Stream integer scheduling](docs/stream-integer-scheduling.md) · [Direct binary64 memory operations](docs/direct-fp-memory.md)
- [GCC comparison: checked pointer induction](docs/affine-streams.md) · [exact outputs and paired timing receipt](benchmarks/affine-streams/verification.json)
- [Reflective-room lighting math: Cicada versus C](docs/prepared-ray.md) · [exact scene and paired timings](benchmarks/prepared-ray/verification.json)
- [World-space adaptive lighting cache, C and native Cicada](docs/adaptive-light-cache.md) · [native exact-pixel receipt](benchmarks/adaptive-light-cache/cicada-verification.json)
- [Fused reflective-room light mathematics](docs/unnormalized-lighting.md) · [native/C exact scene and timing receipt](benchmarks/unnormalized-lighting/verification.json)
- [GCC/Star Thought matched machine-code audit](docs/c-codegen-audit.md) · [static counts and paired controls](benchmarks/c-codegen-audit/verification.json)
- [Experimental machine spill allocation](docs/machine-spill-allocation.md): opt-in physical CFG webs, exact output, measured limitations. Off by default.
- [Machine copy coalescing](docs/machine-copy-coalescing.md): opt-in physical producer retargeting and loop-weighted cost, recovers the earlier experimental ray regression; default unchanged.
- [Machine value propagation and dead writes](docs/machine-value-dce.md): independent opt-in CFG equality/demand analysis, exact outputs and measured limitations.
- [Packed vector chains](docs/vector-chains.md): opt-in SSE2 across independent calculations, with measured filter and particle wins, a motion regression, and exact ray-traced pixels.
- [Historical development overview](docs/development-history.md)

## Maturity and limitations

Cicada is developing quickly. The main compiler remains Python-hosted; the smaller native bootstrap does not implement the entire optimizing pipeline. Checked ownership is opt-in and does not offer Rust's general lifetime model. Modules and packages are offline and explicitly pinned; there is no public package registry. Native FFI supports a restricted set of scalar signatures on hosted Linux x64, not arbitrary pointers and callbacks. Vulkan/SPIR-V compute is experimental, with software execution validated; no physical GPU FPS is claimed. Wasm supports a scalar subset, not the native aggregate/runtime model, threads, WebGPU or a full DOM binding system. Do not treat native code or arbitrary Cicada programs as a security sandbox.

## Tests and contributing

```sh
python3 -m unittest discover -s tests
python3 examples/browser-animation/build.py
python3 bootstrap/verify_stage1.py
```

Linux x86-64 is the primary regression-test target. Optional C/Rust/Go/Node, tokenizer and Vulkan tools extend cross-language and browser checks; unavailable optional backends are reported as skipped. See [CONTRIBUTING.md](CONTRIBUTING.md) for test setup, style and how to reproduce an issue, and [language rules](docs/language.md) for the reference grammar.

[Third-party tools and benchmark data provenance](THIRD_PARTY.md) · [Public snapshot and historical evidence](docs/release-snapshot.md)

## License

Cicada is released under the [MIT License](LICENSE). External tools and separately downloaded benchmark assets retain their upstream terms.
