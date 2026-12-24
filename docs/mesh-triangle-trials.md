# Triangle rendering: face loads and dynamic division width

Neither of these compiler-only experiments earned a default change. The compiler, renderer, ABI and benchmark defaults remain identical to historical revision `3708816` (not present in this public snapshot). The earlier opt-in vertex projection pass was **off** in both variants. The point of this round was to isolate triangle work.

## Two independent trials

* **Face-record prefix.** Rust’s indexed face loop fetches adjacent fields directly. Niral can also prove a complete range of face records at loop entry, then load the fields straight into their destinations. The base is kept in the frame across calls, never in a caller-clobbered register. A transitive call-effect check rejects callees that can invalidate the buffer, but allows callees that write its *contents*. Each iteration reads the current field values; failed bounds/alignment/handle probes revert to the original checked path. The earlier combined pilot (which also changed projection) suggested a 1–2% drawing improvement; that did **not** repeat clearly with this change isolated.
* **Depth division width.** The generic x86-64 optimized Rust renderer (`rustc 1.100.1`, LLVM 23.1.5) tests whether the OR of numerator and divisor has any nonzero high 32 bits before choosing a narrower unsigned divide. Niral’s experimental lowering checks for zero first; it uses a 32-bit instruction only when both full i64 values are in `[0, 2³²−1]`. Otherwise the usual signed division/remainder and overflow semantics apply. Rust’s instruction choice is not, by itself, evidence it will improve Niral’s generated loop. It slowed down the helmet triangle pass on both cores.

## Paired measurements

Each cell is the median of 36 same-round candidate/baseline wall-time ratios, expressed in percent. Negative means faster. The triangle phase includes only face reading, validation, setup, coverage and depth writes. The separate ordinary run includes process start, input, projection, drawing and checksum. CPU 8 and CPU 5 are **separate single-core runs**, not parallel rendering or simultaneous speedup. Raw samples, medians, checksums, fixture hashes and compiler details are linked below.

| Candidate | Input | Triangle CPU 8 | Triangle CPU 5 | Whole CPU 8 | Whole CPU 5 |
| --- | --- | ---: | ---: | ---: | ---: |
| Face-record prefix | Flight Helmet | −0.78% | +0.23% | +1.31% | +0.12% |
| Face-record prefix | Terrain | −0.84% | −0.27% | −2.39% | +1.61% |
| Dynamic division width | Flight Helmet | +5.17% | +2.57% | +2.60% | +0.51% |
| Dynamic division width | Terrain | +1.14% | +0.10% | +1.85% | −2.23% |

Each ordinary candidate matched optimized Rust on **1,728,000 packed color/depth values per full scene**, the 16-sample reviewed case, and the independent 624- and 11,520-sample geometry oracles. The marked phase binaries also matched the two full images; every timed checksum was checked. The separate [candidate oracle](../benchmarks/real-world/experiments/mesh-depth-trials/verify_candidates.py) checked 547 signed operand pairs against Python integer arithmetic, the four zero/overflow special cases, and seven alias/range/early-return cases across four modes. A recursively reachable buffer free suppressed face-pointer caching. The unmodified delivery compiler passed the full 157-test suite; its native bootstrap reproduced the shipped 79,227-byte executable (`512879b68a05442a8206236431bf10b39344caa7ce2c7e6c1a6eb6744dd5f379`).

[Face CPU 8](../benchmarks/real-world/experiments/mesh-depth-trials/face-prefix-cpu8.json) · [face CPU 5](../benchmarks/real-world/experiments/mesh-depth-trials/face-prefix-cpu5.json) · [division CPU 8](../benchmarks/real-world/experiments/mesh-depth-trials/depth-width-cpu8.json) · [division CPU 5](../benchmarks/real-world/experiments/mesh-depth-trials/depth-width-cpu5.json). Each file contains the ordinary and phase reports plus hashes of the original JSON files. [Face patch](../benchmarks/real-world/experiments/mesh-depth-trials/face-prefix.patch) and [division patch](../benchmarks/real-world/experiments/mesh-depth-trials/depth-width.patch) are research artifacts only; neither runs in normal builds.

## Reproduce

Apply each patch to a **separate clean checkout** of baseline 3708816 with `git apply /path/to/experiment.patch`. Use the two pinned files from [the input instructions](../benchmarks/real-world/README.md). From each candidate checkout:

```sh
for cpu in 8 5; do
  taskset -c "$cpu" python3 benchmarks/real-world/profile_compiler_pair.py "$FIXTURES" \
    --reference-root "$BASELINE" --runs 36 --output "phase-$cpu.json"
  taskset -c "$cpu" python3 benchmarks/real-world/bench_mesh.py "$FIXTURES" \
    --reference-root "$BASELINE" --compiler-only --runs 36 --output "ordinary-$cpu.json"
done
```

Run `python3 benchmarks/real-world/experiments/mesh-depth-trials/verify_candidates.py "$FACE_CHECKOUT" "$DIVISION_CHECKOUT"` from the checkout containing this report. It needs Linux x64, Python and a C compiler.

