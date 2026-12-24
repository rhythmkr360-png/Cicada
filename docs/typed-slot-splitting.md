# Different values need not share storage because they share a source ID

In Niral, a numbered local can be declared again **after its scope ends**. The volume renderer uses `$9` as a binary64 sample coordinate inside a loop and as an integer grain value after the loop. They never coexist. The previous native allocator treated them as one local with two possible types, so neither the floating-point nor the integer register pool would take it. The result was repeated loads and stores inside 1.77 million samples per frame.

Native `-O3` now separates these disjoint values *internally*. There is no need to change either declaration, globally renumber a program, or teach the compiler about volumes. The saved source, packed AST, stable IDs, error rules, ABI and Vulkan compiler are unchanged.

## How it works

For each already-checked function, the [slot allocator](../slot_reuse.py) collects the types seen at each source ID. If an ID has more than one type, it gives each additional type a fresh internal ID. **No assignment can change the type of a live binding**: the checker rejects both a mismatched assignment and re-declaring a still-live ID. Therefore `(slot, type)` suffices to separate the implicated declarations. Reads, writes and every branch/back edge of a given typed value stay connected. Parameters retain their ABI slots. Earlier range/proof metadata is copied, not inferred again. The rewrite does not move, duplicate, discard, or reassociate computations.

The existing control-flow liveness and coloring passes then decide which values can share physical storage. The split is bounded by the existing 512-slot analysis budget; if expansion would exceed it, the prior allocator is used. If every ID already has one type, the check uses the existing profile and makes **no extra syntax-tree traversal**. `--no-split-typed-slots` restores prior native behavior. The split isn't enabled below `-O3`. This is not general SSA construction or splitting arbitrary same-type live ranges.

For comparison, [Rust's MIR](https://rustc-dev-guide.rust-lang.org/mir/index.html#mir-data-types) identifies locals by internal declarations; [LLVM's target register interface](https://llvm.org/docs/CodeGenerator.html#the-targetregisterinfo-class) associates each instruction-selected virtual register with an eligible register class. Niral applies the simpler relevant idea: a reusable source spelling should not tie together unrelated values of different types. Its own direct emitter still generates the machine code.

## Evidence

Ordinary 256×144 volume program, 48 samples per pixel, same source and inputs in all builds. Four reused IDs split. The number of static instructions referencing stack-frame locals inside the sample loop fell **from 22 to 9** (all paths counted once, not a hardware traffic measurement). Disassemble the old executable from file offset `0x1159` to before `0x1366`; the new one from `0x1169` to before `0x1356`, e.g. with GNU objdump's `-b binary -m i386:x86-64 -D -M intel`. Both executables are 14,128 bytes including headers, sections and alignment.

Two warmup rounds, then 36 interleaved paired rounds pinned to one logical CPU at a time. Repeat used the reversed contender order and a second logical CPU on the same host. Full-frame outputs matched independent integer-geometry reference pixels for all six poses (221,184 pixels per implementation). These are CPU **offscreen** times, not display or hardware-GPU FPS.

| Median ms per post-first frame | Previous Niral | New Niral | Rust | C++ |
|---|---:|---:|---:|---:|
| CPU 8 | 17.06 | 12.70 | 8.65 | 7.63 |
| CPU 5 | 18.03 | 12.83 | 9.26 | 7.88 |

Median **within-round** time reductions were 27% and 31%; new Niral won 71 of 72 pairs. These percentages use paired observations, not ratios of table medians. A timed process renders six frames; the frame metric averages the five after the first. Median six-frame whole-process time including startup and I/O was 104.31 → 76.71 ms and 108.84 → 79.20 ms. Native Niral reaches about **78 equivalent frames/s** here, but C++ and Rust are still faster.

A separate [Blue Marble row-exposure program](../benchmarks/typed-slots/row_tone.nr) measures each row's RMS intensity in floating point and then adjusts byte pixels in a second loop. It reuses two IDs at different types. All 587,776 output bytes matched a Python reference using exact integer sums of squares. **No repeatable speedup:** 3.71 → 3.73 ms and 4.36 → 4.35 ms for the whole process; 17/36 and 19/36 pairs faster. Allocation is not necessarily the limiting cost. The existing grayscale, central-difference gradient, Flight Helmet and sphere/floor ray programs have no mixed-type slots at this stage. All four binaries were byte-identical with the switch on/off; timing differences for those controls are noise.

An alternative tried borrowing volatile floating-point registers in call-free leaf functions. An exploratory volume-only comparison (two warmup, 12 samples on each CPU) saw essentially no change alone or on top of splitting, so **no new ABI/register-clobber rules were kept**. The selected change uses the existing register pool.

[CPU 8 raw measurements](../benchmarks/typed-slots/primary.json) · [CPU 5 repeat](../benchmarks/typed-slots/repeat.json) · [verification](../benchmarks/typed-slots/verification.json) · [focused tests](../tests/test_typed_slots.py)

## Reproduce

Supply the pinned Flight Helmet GLTF/bin and NASA Blue Marble JPEG used by the [real-input suite](../benchmarks/real-world/bench_real.py). Check out previous commit `e947c918fd1e67cea3b4f8904d0a45506ef2e849` separately; the harness checks each disabled executable against that compiler before timing. Select logical CPUs permitted on your machine:

```sh
python3 benchmarks/bound-inlining/bench_bindings.py fixtures --study typed-slots --baseline ../niral-previous --cpu 8 --rounds 36 --output primary.json
python3 benchmarks/bound-inlining/bench_bindings.py fixtures --study typed-slots --baseline ../niral-previous --cpu 5 --rounds 36 --reverse-order --output repeat.json
python3 niral.py opt-report benchmarks/volume-rays/volume.nr -O 3
python3 -m unittest discover -s tests -p test_typed_slots.py -v
```

The focused suite covers loop-carried writes and joins, nested branches and early returns, repeated IDs at three types, source and packed programs, raw NaN/inf/signed-zero/subnormal bits, wrapping integers, trap order, large source IDs, budget fallback and unchanged lower optimization levels. It also checks scalar Windows PE generation, **not Windows execution**. No physical GPU was measured.
