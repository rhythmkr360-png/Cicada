# Preserving incoming floating-point registers

On hosted Linux x86-64, typed native Cicada functions use a private internal
register convention. Up to eight floating-point locals occupy XMM8–15. A
private call preserves the caller's occupied high registers even though
external System V ABI calls may legally clobber every XMM register.

## The bug and repair

Previously a function saved the high registers it allocated itself. An
intermediate function with no floating-point locals could still call
`printf`, `fflush`, or another external runtime operation. That operation
could destroy an ancestor's live high-register value without the intermediate
function ever allocating that register.

Typed Linux O2/O3 compilation now prepares each optimized function once,
using the same compacted slot and register plan as emission. The verifier
propagates the union of possible incoming high-register masks along all
remaining direct calls, including recursive cycles, until the masks stop
changing. It preserves the original local-register save set and adds incoming
ancestor registers at a function that may directly call external code.
Normal per-call saves still protect that function's own floating locals.
The report counter `private_fp_ancestor_preservations_added` identifies extra
register saves needed by this repair.

The proof is deliberately limited to supported, closed, direct call graphs.
Foreign declarations, actual parallel dispatch, unknown instructions, and oversized
analysis graphs use a conservative fallback: functions with possible direct
external calls save all XMM8–15 on entry. Nonreturning trap paths do not need
restoration. A parallel worker request that cannot produce any actual dispatcher retains the closed-world proof and identical serial output code. Existing Windows ABI preservation and freestanding behavior are
unchanged. The repair does not change floating-point arithmetic, rounding,
NaN payloads, or exception handling.

## Verification

Run the targeted tests:

```sh
python3 -m unittest discover -s tests -p test_private_fp_preservation.py -v
```

The tests include an adversarial but ABI-valid shared library which overwrites
all high XMM registers on external calls, ancestor values spanning recursive
integer-only intermediates, multiple callers, unsupported-graph fallback,
parallel/foreign boundaries, and bitwise exceptional floating-point values
under all four rounding modes. On the pinned pre-repair compiler, the clobber
test lost the live values. With this repair they survive.

The independent comparison against commit
`8b16243c5c6e2ac72011404d9799a014af83b22e` checks all 64,000 pixels in the
reflective room against the strict C++ reference and all output buffers in a
neural training workload against both C++ and a Python oracle. In the isolated
safety-only build, both benchmark executables were byte-identical to their
pre-repair versions. The integrated compiler with the [local-lane SIMD optimization](local-lane-simd.md) independently reproduces both exact executable identities and all outputs. This supports no regression for those particular binaries;
it makes no general speed claim.

```sh
python3 benchmarks/private-fp-preservation/verify.py \
  --baseline ../pinned-parent --output report.json
```

The script assumes a checkout of that exact baseline and a C++17 compiler.
When assessing the repair separately from subsequent optimizations, additional
compiler ablation flags can be supplied as `--candidate-option=FLAG` if the
current compiler supports them. The isolated verification result is stored in
`benchmarks/private-fp-preservation/safety-verification.json`.

## Rejected optimization

A separate prototype attempted to remove high-register saves that no caller
could need. The prototype preserved the corrected ABI and exact outputs, but
24 interleaved rounds per pinned CPU showed no reliable room speedup and
roughly 3.3% slower paired neural training. It was rejected; there is no such
elision option in the shipped compiler. The historical raw timing receipt in
`benchmarks/private-fp-preservation/elision-experiment.json` is labeled
`rejected_not_shipped` and is not a performance claim for the repair.
