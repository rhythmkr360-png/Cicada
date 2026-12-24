# Development overview (historical)

This is the detailed prepublication feature and benchmark overview. Commands run from the repository root. Predecessor measurements retain their original results and name; historical baseline revisions are not part of the new public repository. See [current README](../README.md) and [reproducing benchmarks](benchmark-repro.md) for current entry points.

# Cicada 0.7 — Star Thought native compiler

**An AI-oriented, symbol-first programming language with a directly encoded binary AST and native compilation.**

Previously named Niral, **Cicada** is the language and **Star Thought** is its direct native compiler. The name does not change the underlying implementation. Start with `python3 cicada.py run examples/hello.cicada --ownership checked`. Existing `niral.py` commands, `.nr` source, `.nb` packed programs, project/package formats and benchmark artifacts remain compatible. See the [name and compatibility guide](../docs/cicada.md).

Cicada deliberately separates three things:
1. **AI-editable source** uses a small ASCII grammar, numeric function IDs and numbered variable slots, instead of words like `function`, `return`, `while`, or repeated identifiers.
2. **Packed storage** records the program as byte opcodes, bit-packed signatures and variable-length integers. Common operands take one byte. This is not compressed source text.
3. **Execution** generates x86-64 CPU machine-code bytes and writes an ELF64 (Linux) or PE32+ (Windows) executable directly. It does not generate C, assembly text or call an external compiler, assembler or linker. The previous C backend is retained as an optional reference implementation.

This is a working **experimental prototype**, not a production Rust replacement.

The experimental [WebAssembly backend](../docs/wasm.md) directly emits checked scalar Wasm for browser use, including an allowlisted Canvas 2D interface. Try the [interactive offline animation](../examples/browser-animation/standalone.html) compiled from Cicada; arrays, records and other native features are not yet supported by the Wasm backend.

The reference compiler now supports [first-class typed array and structural record references](../docs/typed-aggregates.md): `D(100)` creates 100 double elements, `r(id)(7,3.5)` creates a mixed record, and `$0[index]` is checked access. Type errors are rejected before code generation, and the original byte-buffer ABI is retained. The default retains manual release and aliasable handles. [Opt-in checked ownership](../docs/checked-ownership.md) additionally verifies moves, nonescaping call borrows and release/transfer on every normal exit; it is not Rust's full ownership system. New syntax/packed signatures work in the reference frontend; native stage1 support remains pending.

The reference frontend also supports [local modules and explicit imports](../docs/local-modules.md). Libraries keep their own short numeric IDs and share only named exports. Two example sensor programs consume the same libraries; the packed format and legacy `--lib` mode are unchanged.

The first [standard library and offline package locks](../docs/local-packages.md) build on those modules. Pin local versions, review a reproducible lock, and borrow typed arrays for searching, copying and numerics. Two example programs consume the same vendored libraries; ordinary builds verify the lock without network access.

The reference compiler can [call existing C libraries](../docs/foreign-abi.md) on hosted Linux x86-64. Declare a fixed `int64_t` / `double` prototype, explicitly approve that exact import, and call it using an ordinary Cicada function ID. The survey example uses the system’s `hypot` with no C build step. Pointers, callbacks, Windows and checked-ownership FFI are not supported.

The reference frontend supports [explicit generic functions](../docs/generic-functions.md): one typed search body can serve integer and double arrays. Each declared version is checked and compiled as an ordinary function with a stable ID; there is no runtime dispatch.

A [paired edit-efficiency benchmark](../docs/ai-edit-efficiency.md) now accounts for lookup, fallback, scripted replay and retries. One focused packet is smaller; cross-module and broad edits can favor the whole source. All results are local tokenizer/author-validated measurements, not actual AI token usage. An optional matching usage-ledger importer supports independent authorized model trials.

The [seven-language comparison](../docs/cross-language-ai-editing.md) measures the same verified search, array-smoothing and shared-module tasks in Niral, Python, JavaScript, Rust, C++, C and Go. In these examples Python/JavaScript/Rust/Go use fewer tokens than Niral; Niral beats C and narrowly C++. Standard-library breadth and generic composition matter more than punctuation alone. These are local public-tokenizer counts, not actual LLM usage.

Checked named source supports [lexical owners with `using`](../docs/scoped-cleanup.md): owned arrays and flat records are released on scope exit or before returning; a direct owner return transfers it. This is opt-in checked source and preserves the existing explicit release and packed AST.

For a quick program, [top-level named scripts](../docs/scripts.md) need no `:names` header, entry-function wrapper or final zero return. For example, `for j in 5{!j;}` runs directly as the ordinary `@0()i` entrypoint. Explicit named and numeric source declarations remain supported.

The [readable named-source frontend](../docs/readable-source.md) adds opt-in `:names`, scoped local/parameter names, stable-ID aliases, ordinary compound assignment and explicit cross-template calls. It packs to the same concrete AST. The fixed search rewrite cuts raw tokens from 229 to 168; complete-prompt savings are smaller and project/demo packets can grow. Both numeric and named source remain supported.

Readable Cicada now also has [ordered sums, indexed extrema and compact scalar statements](../docs/ordered-reductions.md), including direct nested row sums, first-tie index selection with `top`/`bottom`, `count`/`any`/`all` over predicates, and scalar `clamp`. [Run a complete readings example](../examples/readings.cicada). [Compact signatures, one-statement bodies and block maps](../docs/compact-bodies.md) reduce repeated annotations and allow one-pass owned array construction with ordinary statements. [Find, scan and filter](../docs/array-queries.md) express first-match search, prefix accumulations and stable exact-length filtering in typed arrays. [Sort, reverse, unique and zip](../docs/array-transforms.md) create fresh typed arrays with stable numerical ordering, exact distinct values and paired element transforms. The existing forms retain their meaning. [Rolling windows, comparison chains and scalar min/max](../docs/rolling-windows.md) further shorten checked named source.

[Adjacent streams, complete blocks and integer divmod](../docs/stream-windows.md) support ordered neighboring snapshots, explicit full-block windows and one-quotient signed quotient/remainder declarations with ordinary typed AST lowering. [Seeded extrema and consecutive-run updates](../docs/aggregate-updates.md) let one ordinary loop collect several streaming statistics with explicit state, one candidate/predicate evaluation and no hidden second pass. [Array value and window iteration](../docs/value-iteration.md) also reads named arrays once per visited element, removes indexing boilerplate and supports direct ordered reducers without materialized slices. Readable Cicada also supports [ordered map, fold and counted loops](../docs/declarative-iteration.md). They remove handwritten iteration plumbing but still lower to ordinary checked native code; the measured cost of explaining new syntax is reported alongside source savings.

[Standard library 0.2](../docs/stdlib-v02.md) adds generic sequence algorithms, owned copy/slice, scalar clamp and checked integer arithmetic, using short explicit source imports in named projects. The prior version and lock format remain compatible.

A [checked edit slice](../docs/edit-slices.md) can retrieve one complete named target, its actual dependencies and impacted tests while summarizing other caller bodies. The separate editable catalog and complete fallback make discovery costs explicit.

A [snapshot-bound fragment patch](../docs/fragment-patches.md) can edit a single exact token-aligned piece of a named function without re-emitting its declaration. The existing whole-definition patch remains available.

The [compact AI context command](../docs/ai-context.md) gives a checked snapshot of one or several project roots, deduplicated authored generic bodies, exact pinned-library contracts, transitive caller/test impact and guarded patch provenance. Its structured model-text payload reduces the previous complete warm token packets on the fixed workloads while keeping original bytes retrievable. It is not yet lower-token than Python or Rust on the matched comparison.

## New in v0.7 — native self-hosting

**Cicada can now rebuild its own compiler from Cicada source or packed AST without Python.** The included [79 KB Linux x64 native compiler](../bootstrap/niral-stage1-linux-x64) implements a text parser, canonical packer, type checker, direct machine-code generator and ELF writer in Cicada. Successive self-builds from text and packed AST reproduce exactly the shipped binary.

```sh
./bootstrap/niral-stage1-linux-x64 examples/demo.nr /tmp/niral-demo
/tmp/niral-demo
./bootstrap/niral-stage1-linux-x64 bootstrap/stage1.nr /tmp/niral-rebuilt
cmp /tmp/niral-rebuilt bootstrap/niral-stage1-linux-x64
```

It now handles integer, boolean and floating-point programs, loops, branches, recursion, strings and files, including the existing 3D raytracer. All 230,400 rendered pixels matched optimized C. Native compilation was 2.854 ms vs 284.418 ms for the optimizing Python compiler (single observed builds); the straightforward generated raytracer was slower, with a 645.639 ms median versus 116.379 ms for Niral -O3 and 99.863 ms for C -O3. **The full optimizing backend is still Python-hosted.** Stage1 embeds a 9.8 KB native runtime seed generated once by the original emitter; later generations reuse it without Python. See [self-hosting report and limitations](../docs/self-host-v07.md).

## v0.6 — bootstrap foundation (historical)

Cicada now has checked native byte buffers, UTF-8 string literals, heap allocation and resizing, integer and floating-point arrays/record fields, binary file I/O and process arguments. Two additive packed-AST opcodes preserve all earlier program encodings. [Runtime documentation](../docs/runtime-v06.md) describes the stable `xN(...)` operations and bundled library.

Native Linux x86-64 programs can [generate independent integer cells on multiple CPU cores](../docs/native-parallel-map.md) with a checked, synchronous `x21` map. Repeated parallel maps [reuse sleeping worker threads](../docs/native-worker-pool.md). The [x22 input map](../docs/parallel-input-map.md) uses the same team to transform existing checked i64 buffers. [x23](../docs/compact-input-map.md) transforms compact little-endian u32 cells (such as RGBA8) without expanding them to eight-byte words. The voxel example produces identical face masks at 1–8 workers; small batches should stay serial.

Experimental [Vulkan compute kernels](../docs/vulkan-kernels.md): compile a checked x23 function from Cicada to validated SPIR-V and run it with a native host. It now supports [bounded loops and an exact subset of binary64](../docs/bounded-volume-kernels.md): a two-volume ray marcher matches native Cicada, C++, Rust and independent integer geometry, pixel for pixel. Vulkan execution was verified on software only; no physical GPU FPS is claimed. Vulkan is opt-in. A subsequent [native typed inlining pass](../docs/call-value-bindings.md) reduced single-worker time on that volume by about 29%. [Separating differently typed local values](../docs/typed-slot-splitting.md) then reduced CPU time in a fresh paired comparison from 17–18 ms to roughly 13 ms/frame, without editing the program. A separate [exact floating-point scaling rule](../docs/exact-floating-scales.md) lowered it from roughly 12 ms to 10–11 ms/frame and also reduced NASA row-exposure time. Rust and C++ still led on the volume scene.

[Exact bounded integer reciprocals](../docs/bounded-reciprocals.md) shorten proved constant division/remainder expressions and allow more of the surrounding arithmetic to stay in registers. It is a general, source-preserving x64 optimization with exact signed truncation and conservative fallback. In one repeated integer audit the unchanged program took about 10% less paired elapsed time than the previous compiler and was faster than the matched Rust and LLMLang executables; an independent NASA ordered-dither mask took about 17% less. This is not a universal language ranking.

A general [integer loop-bound optimization](../docs/loop-invariant-values.md) also cut paired NASA edge-filter time by 4–5% and a binary file-pattern search by about 7%, without changing either program or adding a language feature. Mesh and ray-renderer binaries stayed identical in that comparison.

[Resolving stable buffer handles once per byte loop](../docs/eager-buffer-descriptors.md) subsequently reduced elapsed time by about 10% on the NASA edge filter, 6–9% on row exposure, and 22% on a binary search for a byte pattern. Outputs matched exactly; C++ and Rust still led the edge filter. Mesh and ray-renderer binaries remained unchanged.

The native optimizer can now [process several checked byte records per CPU instruction](../docs/packed-byte-records.md). Without changing the existing NASA grayscale program, it processed four pixels at once and cut paired end-to-end time by 29–33% here. A separate binary-asset byte counter ran in 32–35% less time. This is a CPU result, not a GPU or ray-tracing speedup.

The same compiler can [process two binary64 records together](../docs/packed-double-records.md). Two new workloads (a mesh texture-coordinate transform and photo tone curve) spent roughly half as long inside their compute loops; total program time including file I/O fell only 3–6%. The existing ray and volume programs were unchanged.

[Register scheduling for inlined floating helpers](../docs/float-inline-scheduling.md) now keeps literal operands off the stack. The unchanged volume renderer took 10–11% less paired CPU time; an independent photo shadow mask took about 12% less compute time. All pixels matched integer reference calculations. C++ and Rust still computed both workloads faster on this machine.

[Exact tables for bounded numeric loops](../docs/induction-value-tables.md) cut another 30–31% of the unchanged CPU volume renderer’s time and 29–31% on an independent moving-window photo filter. On this host, Cicada’s automatic tables beat the ordinary C++ and Rust sources on both tests. Manually tabled C++ still rendered the volume faster.

[Exact polynomial loop recurrences](../docs/exact-polynomial-loops.md) now reduce the same volume frame from **5.37–5.55 to 3.32–3.38 ms** on one CPU core. The compiler recognizes bounded linear/quadratic formulas and advances them with additions when it can prove the results are exact. An independent Bézier photo resampler took 13–17% less compute time. The volume beat the former hand-tabled C++ control, but hand-writing the new recurrence in C++ was faster still (2.51–2.64 ms). These are offscreen CPU measurements, not hardware GPU or general language rankings.

[Packed positive reductions](../docs/packed-positive-reductions.md) keep two independent numeric streams and sums in SSE2 registers. On two pinned CPUs the unchanged volume program took another **18–20% less compute time** (3.26–3.36 to 2.68–2.71 ms/frame); an independent NASA photo filter took 12–13% less. Hand-written SIMD in C++ and Rust remained faster on the volume.

[Checked ordered dot products](../docs/ordered-dot-products.md) reduce a 128→64→8 dense network's single-core CPU prediction from 28.8 to 5.61 µs. Rust (5.07 µs) and C++ (4.99–5.00 µs) still lead on this small f64 workload. No inference library or change to source syntax is required. This is not a result for training, GPUs or sparse networks.

[Automatic independent-row tiling](../docs/independent-dot-rows.md) now takes the same dense CPU network from 5.61 to **1.75–1.76 µs** per prediction and about **96 µs for 64 predictions**. The ordinary C++ and Rust loops were slower; equivalent hand-tiled C++ (79 µs) and Rust (90 µs) still beat Cicada on the batch. A separate rectangular matrix product ran 2.9× faster than the prior Niral compiler, with identical output. All numbers use one CPU core.

The direct Linux x64 backend can also [run independent records on multiple CPU cores](../docs/parallel-record-inference.md) with `-O3 --batch-workers 8`. Across four measured sweeps, 1,024 predictions fell from **1.86–1.93 ms to 0.49–0.70 ms** after warmup. One prediction stays serial. The example uses a separate hidden-state buffer region for each prediction; the previous shared-scratch source stays serial and unchanged. These are inference results, not training or GPU results.

[The first complete neural-network training benchmark](../docs/checked-array-streams.md) measures a 128→64→8 dense model updating all 8,776 parameters. A general optimization for checked arrays cut one 256-record CPU training step from **7.28–7.46 ms to 1.11–1.12 ms**, mostly by speeding up gradient accumulation. Hand-tiled C++ (0.75–0.76 ms) and Rust (0.78–0.79 ms) remained faster. This is single-core SGD on synthetic data, not a GPU or accuracy result.

**A Cicada-written bootstrap compiler now works.** Build `bootstrap/stage0.nr` once, then its native 17,712-byte executable compiles a small Cicada source or packed integer-expression program without Python, generating a freestanding x86-64 ELF. [Bootstrap verification](../docs/bootstrap-v06.md) explains the exact subset and 245-byte generated example. This is not yet a full self-hosting compiler.

```sh
python3 cicada.py run examples/memory.nr --lib stdlib/buffers.nr
python3 bootstrap/verify_stage0.py
```

New memory/file operations require the normal Linux x64 backend; scalar Windows and freestanding Linux support are unchanged. All 58 regression tests passed. The earlier 3D workloads generate byte-identical executables with v0.6.

## v0.5 optimization results (historical)

v0.5 optimizes the same native language without changing its packed format. It specializes recursive routines with compile-time constants, reuses local slots with control-flow liveness, hoists repeated invariant calculations, lowers floating-point clamps to branchless SSE2 instructions, writes directly into registers and shortens machine branches. It also preserves floating-point locals across host-runtime calls.

In the unchanged original 3D scene, the seven-run median improved from **153.25 ms (v0.4) to 128.84 ms (v0.5)** versus 102.77 ms for optimized C. All 230,400 pixels matched. With hardware square root enabled in both programs it improved from 101.16 to 83.88 ms versus 46.48 ms for C. Generated executable size increased by 4 KB in both variants; packed source size did not change. See [v0.5 benchmark results](../docs/v0.5-3d.md) and [optimizer notes](../docs/optimizer.md).

## A first program

```
@1(ii)i=$0+$1
@0()i{!@1(20,22);^0;}
&10=@1(3,4)==7
```

- `@1(ii)i`: stable function ID 1, two i64 parameters, i64 result.
- `$0`, `$1`: positional values.
- `@0()i`: executable entry point.
- `!`: print expression; `^`: return.
- `&10`: test ID 10, requires a boolean result.

Ordinary Cicada function IDs do not carry human names. Foreign declarations necessarily encode their native library and symbol names. Keep optional semantic labels in a sidecar or source comments. This helps an AI retain the *meaning* of functions without storing the labels repeatedly in every call.

## Install / run

**Try the demo:** on Windows x64 with Python installed, double-click `RUN-DEMO-WINDOWS.bat`. On Linux x64 with glibc, run `python3 cicada.py run examples/demo.nr`. The repository includes a prebuilt Linux x64 stage1 compiler; other targets are built from source. The demo should print 42, 5050, 6, 144 and 3. Linux was executed and verified; the Windows executable was cross-generated and its PE headers/imports checked, but Windows execution has not been tested.

The full optimizing compiler requires Python 3.10+ and no pip packages, GCC, assembler or linker for the direct backend. Generated executables do not need Python. Normal programs use the host OS runtime library (Linux glibc or Windows msvcrt) for startup and formatted print output. Linux freestanding builds need no dynamic loader or runtime library at all.

Supported direct targets: Linux x86-64 (tested) and Windows x86-64 (experimental; static format verification). ARM64, macOS, mobile platforms and musl Linux are not supported by the direct backend. The optional C backend requires GCC or Clang and can be used on additional hosts.

```sh
python cicada.py check examples/demo.nr
python cicada.py run examples/demo.nr
python cicada.py test examples/demo.nr
```

Build once and execute without Python or the Cicada compiler:

```sh
python cicada.py build examples/demo.nr -o demo -O 3
./demo
```

Windows: use `-o demo.exe`, then `.\demo.exe` in PowerShell or `demo.exe` in CMD.

Cross-compile for either platform from any Python host:
```sh
python cicada.py build examples/demo.nb --target windows-x64 -o demo.exe
python cicada.py build examples/demo.nb --target linux-x64 -o demo
```

To build a **standalone Linux ELF** with no libc or dynamic linker:
```sh
python cicada.py build examples/exit42.nr --target linux-x64 --freestanding -o exit42
./exit42
echo $?
```
Result: exit status 42, executable under 1 KB. Freestanding mode currently supports computation and exit codes, not print/test runner output. Its error traps write directly to Linux stderr via a syscall.

Optional previous compiler for cross-checking:
```sh
python cicada.py run examples/demo.nr --backend c --cc gcc
```
The direct backend is the default. `--backend c` explicitly selects the older C translation path.

### Store as binary

```sh
python cicada.py pack examples/demo.nr -o demo.nb
python cicada.py stats demo.nb
python cicada.py run demo.nb
python cicada.py unpack demo.nb -o restored.nr
```

Both source (.cicada or .nr) and packed (.nb) inputs work with the compiler, checker, inspector, patcher and test runner. Unpack returns canonical source, not formatting or comments. Binary data is portable across hosts, subject to v1 format limits; native executables are not.

### AI editing workflow

Instead of feeding all source code to the model, fetch signatures and dependencies, then just the required functions:

```sh
python cicada.py index examples/demo.nr --tiny
python cicada.py inspect examples/demo.nr 2 --deps --tiny
python cicada.py inspect examples/demo.nr 1
```

To inspect by name or see parameter meanings, supply optional [symbol notes](../docs/symbol-notes.md). Notes never change the packed source or compiler output. See the [editing-context token benchmark](../docs/context-benchmark.md) for measured retrieval costs and whole-source comparisons. Use [`edit-context`](../docs/edit-context.md) to retrieve callers and affected in-source tests with one target.

The JSON inspector includes a SHA-256 digest for stale-edit detection. The tiny inspector emits only canonical code. The tiny index prints signature, direct dependency IDs and an effect marker (!) for printing or checked runtime operations.

Change one body. Copy the demo first so that the original tests stay valid:

```sh
cp examples/demo.nr working.nr
python cicada.py patch working.nr 1 --expr '$0*$1'
python cicada.py test working.nr
```

PowerShell or bash single quotes preserve the dollar signs. For Windows CMD use double quotes around the expression. The patch above changes addition to multiplication; existing test &100 should now fail. Cicada checks types before committing but does not assume every behavior change is correct.

For concurrent editing, supply `--expect SHA256` with the digest returned by inspection. The patcher refuses a stale matching-function digest. This is a stale edit check, not a distributed locking mechanism. `--definition '@1(ii)i=$0*$1'` replaces a whole function, with matching ID/kind. Text edits preserve all non-target text; binary edits reencode the program. Invalid changes do not overwrite the input.

## Syntax card

| Symbol | Meaning | Example |
|---|---|---|
| @ID | Function definition or call | `@1(ii)i=$0+$1`; `@1(2,3)` |
| $ID | Slot reference | `$0` |
| i | Signed 64-bit integer | `@1(i)i` |
| d | 64-bit floating point | `@1(d)d` |
| b | Boolean | `@1(b)b` |
| T / F | True / false | `T` |
| $ID:= | Declare inferred slot | `$2:=1;` |
| $ID:TYPE= | Declare typed slot | `$2:i=1;` |
| $ID= | Assign | `$2=$2+1;` |
| ^ | Return | `^$2;` |
| ! | Print statement / logical not in expressions | `!$2;`; `!T` |
| ? … {…} : {…} | If/else (else optional) | `?$0>0{^1;}:{^0;}` |
| ~ … {…} | While | `~$0>0{$0=$0-1;}` |
| &ID | Native test definition | `&10=@1(2,3)==5` |
| i(), d(), b() | Explicit numeric/boolean casts | `d(42)` |
| s() | Hardware square root (double) | `s(9.0)` |
| # | Line comment | `# optional semantics` |

Arithmetic: `+ - * / %` (remainder only for integers). Comparison: `== != < <= > >=`. Boolean: `&& || !`. Parentheses control precedence. Statements end with semicolons except blocks. Top-level declarations use no required end delimiter.

Read [language details](../docs/language.md), [binary format](../docs/binary-format.md) and [native backend details](../docs/native-backend.md).

## Measured results

`python bench.py` compares one equivalent arithmetic kernel (40 million loop steps) built at -O3. It checks outputs first and reports median execution time over seven runs, including process startup but not compilation.

Storage figures are unchanged from v0.1:

| Equivalent input | Source bytes | Gzip bytes |
|---|---:|---:|
| Conventional C | 345 | 226 |
| Conventional Rust | 239 | 173 |
| Niral symbolic source | 97 | 103 |
| Niral packed binary AST | 65 | 86 |

For this particular program, the packed AST was **72.8% smaller than Rust source** and 33.0% smaller than Niral source. These are bytes, not LLM tokens. Source formatting and benchmark choice affect the comparison. General purpose compression can outperform the AST format on large repetitive files, and tiny programs may gain little from packing.

Historical v0.3 benchmark suite (Linux x64, milliseconds; lower is better):

| 40-million-iteration workload | Niral v0.2 -O3 | Niral v0.3 -O3 | C -O3 |
|---|---:|---:|---:|
| modular recurrence | 202.28 | 92.17 | 159.21 |
| paired floating-point recurrence | 117.22 | 36.22 | 38.25 |
| function-call recurrence | 71.03 | 47.76 | 48.37 |

Every implementation produced matching outputs before timing. All timings are median milliseconds from seven runs of each 40-million-iteration workload, including process startup and excluding compilation. Both direct Niral versions generated 8,640-byte normal Linux executables on these cases; optimized C produced about 16 KB. Source storage remains unchanged.

See `docs/benchmark-suite-v03.json` for raw medians, ranges, exact outputs and optimization counts. The original v0.1 and v0.2 measurements are preserved in their respective JSON files. No Rust compiler was installed here, so no Rust runtime was measured. These three microbenchmarks don't justify a blanket C/Rust performance claim.

Run the comparison yourself:
```sh
python benchmark-suite.py --baseline ../Niral-v0.5
python cicada.py opt-report examples/benchmark-simd.nr
```
Omit the baseline flag if you don't have v0.5 extracted next to v0.6.

## Real 3D scene

The full CPU ray-tracing benchmark is reproducible from source. The [renderer optimization report](../docs/ray-tracing-optimization.md) separately compares the original scene with the faster pixel-identical Cicada variant. The current [3D benchmark methodology](../docs/benchmark-3d.md) describes the optimized Rust and C baselines, pixel checks, and what is timed:

```sh
python benchmarks/3d/bench_scene.py
python benchmarks/3d/bench_scene.py --hardware-sqrt --output benchmarks/3d/run/hardware
```

All implementations render the same original 640×360 scene with four samples per pixel, shadows, lighting and reflections. The script verifies every RGB pixel against the reference before timing. See [3D benchmark report](../docs/v0.5-3d.md) for measured results, the remaining C performance gap and the source code. Defaults generate files under the ignored `benchmarks/3d/run/` directory.

## Indexed terrain benchmark

The separate [terrain workload](../benchmarks/terrain/README.md) checks indexed mesh projection, triangle coverage, and depth-buffer updates in Cicada and optimized Rust. It tests memory access rather than repeating another sphere-ray-tracing setting.

The Linux x64 compiler now [inlines checked buffer access at -O3](../docs/checked-buffer-inlining.md). Use `--no-inline-buffers` to keep runtime helper calls without disabling other optimizations.

At `-O3`, eligible sequential loops can also use [checked row and range hoisting](../docs/checked-buffer-ranges.md).

An [opt-in indexed-record proof](../docs/mesh-indexed-records.md) cut mesh vertex-projection time by 26–28% in paired trials. It is off by default because whole-render results were mixed.

The optimizing backend also [schedules pure integer arithmetic in registers](../docs/integer-register-scheduling.md).

An [opt-in division range experiment](../docs/division-range-experiment.md) speeds up an RGBA conversion when the compiler can prove the operands fit 32 bits.

The [RGBA cross-language benchmark](../docs/rgba-cross-language.md) compares C and Rust with Cicada's automatically proved four-byte pixel loop.

## Verification

```sh
python -m unittest discover -s tests -v
python bench.py
```

The suite checks binary round-trips, recursive functions, control flow, strict typing, scope, integer arithmetic, invalid binary handling, test exit codes, digest-checked patching, native output, direct compilation with an empty PATH and invalid CC setting, integer boundary division, NaN/casts, register preservation across calls, ELF/PE structure, and freestanding execution. The additional optimizer suite covers randomized program differential checks, range proof/fallback, SIMD machine-byte verification, inlining and trapping argument preservation. See docs/test-results-v06.txt.

## Important limitations and next steps

- AI tokenizers do **not** necessarily save tokens on compact symbols. Binary programs cannot be sent directly to ordinary LLMs as raw model tokens. Measure with your actual tokenizer and use the targeted index/inspect workflow to reduce retrieval.
- Cicada has checked byte buffers, heap allocation, UTF-8 byte strings, first-class scalar-array and flat structural record references, and explicit release. The reference frontend optionally checks scoped ownership for these flat aggregate types. Its generic functions have one explicit scalar type parameter, including the corresponding typed arrays and flat-record fields; no inference or traits. It does not yet have general named/nested aggregate types, escaping borrows, Unicode indexing, general references, unrestricted concurrency or debugging symbols. Reference-frontend local modules, locked offline packages, and explicitly approved scalar Linux C ABI imports are supported; the native stage1 compiler still implements a smaller subset.
- Cicada does not expose raw pointers; heap buffers use runtime-checked integer handles. That eliminates many memory bugs but does not establish formal safety. Recursion can exhaust the stack, loops can run forever, and running unknown programs is **not sandboxed**.
- The optimizing reference compiler uses Python to directly emit x86-64 machine code; native stage1 also emits machine code directly. There is no C/LLVM intermediate in the default backend. The optimizer now implements instruction elimination, local register allocation/scheduling, limited inlining, counted-loop optimization and limited SSE2 vectorization (paired recurrences and proved byte- or binary64-record loops). Optimized C is still faster on some workloads, and general-purpose vectorization, better register scheduling and further instruction-level optimization remain future work. The full optimizing compiler is still Python-hosted. The native stage1 compiler can self-host, but does not yet implement the optimizations or full tooling. Windows runtime tests, ASLR/relocation, unwind/debug info, comprehensive fuzzing and more architectures remain to be done.
- Recommended next work: extending checked ownership to slices and owned arguments, named and nested aggregate types, typed slices/imports, binary modules/imports, typed IR validation or fuzzing, benchmark suite and tokenizer-specific evaluation, additional optimizing IR passes, native compiler bootstrapping and IDE tooling.
