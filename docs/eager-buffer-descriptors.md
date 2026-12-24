# Resolve stable byte-buffer handles once per loop

A Niral buffer is a checked handle, not a machine pointer. The previous native compiler already cached its data address and length. But each access inside a hot loop still asked whether that cache was ready. A stencil that reads four neighboring pixels and writes the result paid for five such tests per pixel. The new compiler prepares the eligible buffers before the loop, and moves the invalid-handle diagnostic to the path taken only if an actual access fails. **Bounds and byte-store value checks remain.** The application and the source language do not change.

## What can move?

* In normal, single-threaded Linux x86-64 native `-O3` programs, the compiler can prepare up to two frequently used, unchanged local handles. It must see at least two byte-read/write sites across them. Modules that reference the bulk thread/GPU operations `x21`, `x22` or `x23`, proven-span paths, other targets and other optimization levels retain the previous emitter. So do wide-only loops: early experiments changed the mesh binary without showing a repeatable mesh win.
* An ordinary handle lookup can trap; a speculative lookup must not. The loop preheader stores the data address and appropriate length for a live handle; an invalid handle produces a null address and zero length instead. The runtime gives a *valid* empty buffer a non-null address so these cases remain distinguishable. The safe probe observes only runtime metadata. No application memory is read or written early.
* Each byte access checks its offset against the byte length with one unsigned comparison. Each eight-byte integer or floating access uses the exclusive word-start limit `max(0, byte_length - 7)`. Negative or huge offsets, partial words and invalid handles therefore fail without computing an overflowing end address. Only on failure does the cold code distinguish “invalid buffer handle” from “buffer access out of bounds.” Reading a buffer’s length also checks handle validity.
* Offset and value expressions still execute once, left to right. An invalid handle never traps in a skipped branch or zero-trip loop. On the first access that fails, argument side effects, other traps, bounds errors and out-of-range byte-store errors keep their original order. Only the descriptor is cached, never payload bytes: aliased writes remain visible.
* This reuses the existing transitive analysis of loop bodies **and conditions**. A redefined local cannot be cached. If a call or builtin may allocate, resize or free an underlying buffer, change the handle table or has unknown effects, no eager probe is made across it. Each eligible loop uses its own frame slots and releases them afterward.
* `--no-eager-buffer-descriptors` on `build`, `run`, `test` or `opt-report` restores the prior eager-disabled emitter. Disabling checked-buffer inlining or range hoisting also disables this pass. The C backend, shader emitter, stage-1 compiler, packed format and runtime ABI are unchanged. This is not general load motion, vectorization, or a proof that bounds checks may be omitted. A short or cold loop can still pay setup cost without any throughput gain.

## What changed in machine code?

On the included NASA edge filter (1,024 × 574), the native inner loop went from **703 to 281 bytes**. The five readiness tests (four neighbors, one output) disappear from each of the 584,584 interior pixels: 2,922,920 readiness checks avoided, not 2,922,920 handle-table lookups. Five access bounds branches and the byte-store value check remain. The full ELF stayed 9,384 bytes because of layout alignment.

The equivalent [Rust](../benchmarks/loop-values/gradient.rs) program already has slice lengths and row bases available; its emitted scalar pixel loop still checks the neighboring indices and destination. GCC 14.2 also emits packed SSE2 arithmetic (including `pmullw`) for the equivalent [C++](../benchmarks/loop-values/gradient.cpp) program. Niral narrows the gap here by reducing bookkeeping in its scalar loop, not by matching the C++ vectorizer.

## Paired measurements

Two warmup rounds and 48 interleaved measured rounds on each of two pinned logical CPUs, reversing starting order for the repeat. Other than the one pass switch, old and new use the same compiler settings. Every disabled executable also matched an independent build from `ae26034e329a36e013754c220bc792038888a589`. The times below are process wall medians in milliseconds, including input and checksum, excluding writing the output. “Less time” is the median *within-round* change, not division of the two independent medians. This is one machine, not two independent systems.

| Unmodified program and input | Logical CPU | Before → after (ms) | Paired less time | Faster pairs |
|---|---:|---:|---:|---:|
| Edge filter, NASA Blue Marble | 8 | 4.062 → 3.673 | 9.94% | 31/48 |
| Edge filter, NASA Blue Marble | 5 | 3.947 → 3.642 | 9.94% | 35/48 |
| Row exposure, same image | 8 | 3.046 → 2.841 | 5.93% | 32/48 |
| Row exposure, same image | 5 | 3.192 → 3.065 | 9.22% | 31/48 |
| Byte search, Khronos Flight Helmet binary | 8 | 10.994 → 8.434 | 22.09% | 44/48 |
| Byte search, Khronos Flight Helmet binary | 5 | 10.954 → 8.464 | 21.59% | 46/48 |

On the same edge filter, C++ took 2.809 / 2.881 ms and Rust took 3.044 / 3.332 ms (CPU 8 / CPU 5). Both remained faster than the new Niral build. This was not a comparison of FPS or GPU throughput.

Both image outputs matched their independent oracles on every one of 587,776 bytes. For the four-byte pattern `00 00 80 3f`, the scanner agreed with Python on all 3,227,148 output-mask bytes, with 55,276 overlapping matches. These are raw bytes, not an interpretation of the model’s fields. The unrelated ordinary grayscale converter, sphere/floor ray tracer, volume ray marcher and Flight Helmet/terrain renderer had **byte-identical executables**. Any timing variation for those is noise, not a speedup. Physical GPU performance was not measured.

[Raw CPU 8 samples](../benchmarks/buffer-descriptors/primary.json) · [raw CPU 5 samples](../benchmarks/buffer-descriptors/repeat.json) · [tests, bootstrap, compatibility and binary evidence](../benchmarks/buffer-descriptors/verification.json).

The full suite passed **235/235** tests. The native stage-1 compiler rebuilt itself byte-for-byte, all 28 historical native fixtures retained their bytes, and the integer and volume shader binaries matched the prior checkout. The nine new test methods include 333 directed and seeded buffer histories checked in three compilation modes against an independent byte-array oracle.

## Reproduce

Use the pinned NASA and Khronos inputs in the [real-world benchmark guide](../benchmarks/real-world/README.md). Set up Pillow and native C++/Rust compilers; the full shader checks require the Vulkan tools used in the earlier shader study. Check out `ae26034e329a36e013754c220bc792038888a589` in a separate directory, and substitute two permitted logical CPU numbers.

```sh
python3 benchmarks/bound-inlining/bench_bindings.py fixtures --study buffer-descriptors --baseline ../niral-previous --cpu 8 --rounds 48 --output primary.json
python3 benchmarks/bound-inlining/bench_bindings.py fixtures --study buffer-descriptors --baseline ../niral-previous --cpu 5 --rounds 48 --reverse-order --output repeat.json
python3 -m unittest discover -s tests -p test_buffer_descriptors.py -v
python3 -m unittest discover -s tests -q
python3 bootstrap/verify_stage1.py
python3 benchmarks/volume-rays/verify_compat.py --baseline ../niral-previous --output compat.json
```
