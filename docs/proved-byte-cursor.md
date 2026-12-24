# One byte cursor for checked record loops

On the same Flight Helmet model, the optimized Niral compiler used **6.0–6.4% less elapsed time** than the previous compiler on two pinned logical CPUs. On the seeded terrain scene it used **4.9–7.1% less**. This is a same-source compiler change. The baseline is historical revision `7bdfd29` (not present in this public snapshot); neither renderer, the test inputs, nor the language syntax changed.

## What Rust did differently

Compiling [the same Rust renderer](../benchmarks/terrain/terrain.rs) with rustc 1.100.1 (LLVM 23.1.5), then inspecting the emitted x86-64 assembly, showed that its slice iterator stops at an **end byte offset**. At the end of the inner raster loop it advances the four interpolated values, then uses only:

```asm
add r13, 8         ; next pixel
cmp rcx, r13       ; exclusive end offset
je  .LBB14_127     ; finished this row
```

Niral's existing row guard already calculated whether the whole row fits, but discarded the proven end. It advanced both the source column counter and the offset, repeating the column test on every pixel. Its allocator also put one of the running edge values on the stack. The new compiler keeps the exclusive end in R10; the emitted pixel loop now advances just the offset and compares it with R10. No instruction from the Rust binary is used by the Niral program.

A call-free fast path can temporarily put the cursor and up to two previously spilled scalar recurrence values in unused integer registers (RDI/RSI, **two total**). On this renderer one edge recurrence moves from a stack load/add/store each pixel to a register add; its value is written back after the row. This local allocation does not change Niral's calling convention or global register ranking. The same cursor rule also applies to the final buffer checksum. Timings are end to end, so they do not isolate gains from each part.

## Safety and scope

The optimization only applies to an already-proven fixed-stride span. With two indices, the guarded path requires a nonnegative start, a bounded trip count and a nonwrapping in-bounds end offset; the separate counter must not occur in the body before the increments. After a successful loop Niral restores the counter to the source-level result: the bound for `<`, the bound plus one for `<=`. When the offset itself controls the loop, record alignment relative to the starting offset is checked. A zero-trip loop still skips all handle validation.

A failed guard runs the original checked loop, so odd tails, negative starts, skipped bad handles, earlier effects and the language's existing traps retain their behavior. Calls, nested loops and unrecognized runtime operations cannot enter this fast path. Printing disables register promotion and the cursor change. A nested byte/word/float operation must be covered by the very same handle, cursor and span. Scalar arithmetic and signed divide do not use R10/RDI/RSI as scratch; the cursor's registered offset removes the need for a scratch index even on nested checked accesses. No changes to Windows, freestanding support, bootstrap compiler or packed source format.

## Measurements

Runtime includes process start, file input, projection, rasterization and checksum; excludes builds and full output-file writes. Each cell is an elapsed-time median in milliseconds. Change is the **median of the 36 same-round new/previous ratios**, not the ratio of the displayed medians. Runs were interleaved; each result was checked. These two workloads do not establish a language-wide ranking.

| Input | Logical CPU | Previous Niral | New Niral | Rust | Paired change |
|---|---:|---:|---:|---:|---:|
| Flight Helmet | 8 | 34.55 | 32.35 | 29.46 | −6.42% |
| Flight Helmet | 5 | 36.90 | 34.28 | 32.02 | −5.96% |
| Terrain | 8 | 18.45 | 17.01 | 15.45 | −7.06% |
| Terrain | 5 | 18.57 | 17.20 | 15.39 | −4.94% |

Rust still led. Every one of the **1,728,000 packed color/depth samples per input** matched across both Niral builds and Rust; the hand-checked 16-sample fixture and independent 624- and 11,520-sample brute-force oracles matched too. [Primary raw timings](../benchmarks/real-world/mesh-byte-cursor-primary.json) and [repeat raw timings](../benchmarks/real-world/mesh-byte-cursor-repeat.json) contain the individual samples and source/fixture fingerprints.

[Regression tests](../tests/test_proved_byte_cursor.py) cover cursor live-out, both orders of the two updates, inclusive and exclusive limits, int64 boundaries and wrapping fallback, partially valid and unaligned spans, an index read by the body, multiple concurrent recurrences, nested word/float operations, and traps. They compare optimized code with unoptimized, range-proof-disabled, register-arithmetic-disabled and (where available) C backends.

## Reproduce

Use the input preparation in the [real-world benchmark README](../benchmarks/real-world/README.md); put the previous compiler checkout in `/path/to/7bdfd29`. Select available logical CPUs on your host.

```sh
rustc --edition=2021 -C opt-level=3 -C codegen-units=1 -C target-cpu=x86-64 \
  -C llvm-args=--x86-asm-syntax=intel --emit=asm benchmarks/terrain/terrain.rs -o /tmp/terrain-rust.s
python3 niral.py opt-report benchmarks/terrain/terrain.nr -O 3
for cpu in 8 5; do
  taskset -c "$cpu" python3 benchmarks/real-world/bench_mesh.py /tmp/niral-real-input \
    --reference-root /path/to/7bdfd29 --compiler-only --runs 36 --output "/tmp/cursor-$cpu.json"
done
python3 -m unittest discover -s tests -q
python3 bootstrap/verify_stage1.py
```
