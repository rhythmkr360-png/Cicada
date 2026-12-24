# Keep the operands of inlined floating-point operations in registers

A literal minus a computed helper is common in field evaluation, masks and interpolation. Niral's optimized x86-64 compiler previously loaded the literal, saved it to the stack, evaluated the helper, saved the result, and then read **both** values back. It also emitted a jump over an unreachable trap at the end of a single-return helper. The volume renderer executed that sequence twice on each of its 1,769,472 depth samples per frame.

In the compiled C++ reference, a sphere-norm result and its left-hand constant meet in registers before subtraction; Rust's LLVM backend groups independent samples, but also keeps the final operand order. Niral does not call either implementation. Its new rule delays **loading the literal** until the helper result is ready. The subtractions are not reversed, floating operations are not reassociated, and no fast-math switch is required. Inspecting the compiler report on the unchanged volume program shows two floating spill sites before, zero after. A separate shadow-selection program goes from one to zero.

The rule applies to arithmetic and comparisons with a literal left operand and a straight-line, inlined, binary64-returning right operand. Only bound declarations/assignments followed by one return are admitted. Bindings still run once in the original order, including calls and traps. Reads of mutable locals are **not** delayed. Alternate return paths, reserved volatile registers, other optimization levels and targets retain their prior emission. No source pattern names or function IDs are special. Disable only this optimization with `--no-schedule-float-inlines`. The `opt-report` counter is `scheduled_literal_inline_pairs`.

## CPU measurements

48 paired rounds per logical CPU, two complete warmups, all four orders/positions balanced, one worker. Times are **median milliseconds inside the compute section**. The percentage is the median **per-pair** elapsed-time change, not a ratio of the displayed medians.

| Workload | CPU | Previous Niral | New Niral | C++ | Rust | Paired change |
|---|---:|---:|---:|---:|---:|---:|
| Volume, 256×144×48 depth samples | 8 | 10.386 | 9.053 | 7.346 | 8.245 | −10.9% |
| Same volume | 5 | 10.846 | 9.939 | 8.086 | 8.713 | −9.7% |
| NASA image, inverse smoothstep shadow mask | 8 | 1.357 | 1.206 | 0.406 | 0.891 | −11.9% |
| Same mask | 5 | 1.359 | 1.220 | 0.401 | 0.896 | −12.4% |

Volume improved in 81/96 paired rounds; photo compute improved in 84/96. Reading and writing the photo adds substantial overhead: total Niral process time fell by 6.1% and 7.7% in the paired runs. C++ and Rust remain faster at **computing** both outputs on this machine. The volume numbers would be roughly 101–110 offscreen CPU frames per second at this resolution; they are not display FPS or measurements on a physical GPU. The ordinary sphere/floor renderer is a different program.

Each implementation produced identical bytes for all six volume seeds (221,184 pixels) against the independent integer geometry oracle. The photo workload processed every one of the 587,776 pixels of the pinned NASA Blue Marble grayscale input. Its oracle uses integer arithmetic for `floor(255*(1-t²*(3-2t)))`, with `t=(2*pixel+1)/512`. The same input, not a precomputed lookup table, is processed by all four timed executables.

Initial experiments zeroing the destination before scalar integer-to-float casts and shortening the checked float-to-integer sentinel test did not win consistently on both cores and were not included.

All 264 tests passed with Khronos validation enabled and none skipped. Every one of the 38 previous/disabled executable pairs matched byte-for-byte. Only the eligible volume program and the new photo mask changed on default settings; 36 controls, including the ordinary ray renderer, terrain and existing packed CPU kernels, were unchanged. Both integer and floating-point SPIR-V shaders were byte-identical to the baseline and passed Vulkan 1.1 validation. The shipped stage1 compiler rebuilt byte-for-byte from source and packed AST.

## Reproduce and inspect

Use a clean preceding checkout at `7e3be37846733a672ba89da97aadf4c548fdc9a7`. Linux x86-64, Rust, C++, Pillow and the pinned JPEG are needed for timing. Use accessible CPU IDs on a different host.

```sh
python3 benchmarks/float-inline-scheduling/bench.py --baseline ../niral-before --fixture /path/to/blue-marble.jpg --cpu 8 --rounds 48 --output /tmp/cpu8.json
python3 benchmarks/float-inline-scheduling/bench.py --baseline ../niral-before --fixture /path/to/blue-marble.jpg --cpu 5 --reverse-order --rounds 48 --output /tmp/cpu5.json
python3 niral.py opt-report benchmarks/volume-rays/volume.nr -O3
python3 niral.py opt-report benchmarks/volume-rays/volume.nr -O3 --no-schedule-float-inlines
python3 benchmarks/float-inline-scheduling/verify.py --baseline ../niral-before --output /tmp/verification.json
NIRAL_TEST_VULKAN_VALIDATION=1 python3 -m unittest discover -s tests
python3 bootstrap/verify_stage1.py
```

[First timing run](../benchmarks/float-inline-scheduling/cpu8.json) · [reversed timing run](../benchmarks/float-inline-scheduling/cpu5.json) · [whole-image compatibility](../benchmarks/float-inline-scheduling/verification.json). LLVM/Rust and GCC are comparison compilers, not dependencies of Niral's generated programs.
