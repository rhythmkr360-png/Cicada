# Pressure-aware floating-point local registers

Star Thought's -O3 native scalar emitter normally allocates eight XMM
registers (XMM8–15) to hot binary64 local slots and leaves XMM0–7 available for
arguments and scratch expressions. A scalarized vector calculation can have
many more simultaneously live scalar lanes even after interference coloring.

The hosted Linux x86-64 backend now conditionally borrows up to four
**volatile** XMM registers (XMM7 down through XMM4) for additional hot
homogeneous binary64 slots in a leaf routine. This is a register-pressure
optimization, not a new SIMD value type or reassociated packed arithmetic.
The ordinary scalar instructions and their operand order are unchanged.

## Proof boundaries

The backend works on the typed optimized/scalarized AST; it uses no vector
source metadata and works identically on packed input.

- A candidate must be a hosted Linux x86-64 -O3 leaf after inlining, with
  hot loop-weighted binary64 locals beyond the original eight slots.
  No ordinary residual source call, foreign body, byte literal, parallel
  map or multi-worker backend is admitted. The selector conservatively
  accounts for weighted runtime/libc save costs.
- At least four volatile expression scratch registers remain; deeper
  ordered floating subtrees reserve more via a conservative scratch-demand
  estimate. The selector has a bounded AST scan budget.
- An allocated volatile local may overlap a later incoming FP argument.
  Before any parameter copy, snapshot all overlapping incoming ABI lanes;
  this includes mixed GP/FP register and stack argument signatures.
- Additional locals are volatile under the existing private call ABI.
  The routine is a leaf, and existing known non-clobbering checked memory
  operations use integer temporaries; other runtime and external calls
  preserve **all** allocated FP locals, including the borrowed ones.
  XMM8–15 retain the existing private preservation convention.
- Dedicated SSE2 array, checked span, paired-reduction and row/dot emitters
  retain their full original scratch set. Their candidate shapes exclude
  borrowing; the emitter also gates these specialized paths explicitly
  when the local scratch pool is reduced. Ordinary buffer lookup caching
  and checked scalar operations remain available.
- All arithmetic stays binary64, with the same ordered operations, NaN
  handling, signed zero, sticky flags, rounding controls and synchronous
  exception position. No new FP mask dependency or code-versioning guard
  is required because this does not interleave lanes.

The optimization is deliberately conservative. Windows, freestanding, C,
other optimization levels, non-leaf and low-pressure code retain their
previous code generation. Disable only this allocation rule using
`--no-extra-fp-registers` on native build/run/test/opt-report. The
`borrowed_volatile_float_slots` opt-report counter exposes selected slots.

## Measured results

Twenty-four interleaved runs per workload and pinned CPU; process startup
included, every output checked. The retained implementation and its
ablation reproduce the measured machine code byte for byte.

| Workload | CPU | Original | Borrowed | elapsed reduction |
|---|---:|---:|---:|---:|
| Reflective room (64,000 exact RGB pixels) | 5 | 26.984 ms | 26.870 ms | 0.4% |
| Reflective room | 8 | 27.897 ms | 27.682 ms | 0.8% |
| Coupled four-v3 numerical recurrence (200,000 steps) | 5 | 4.214 ms | 3.812 ms | 9.5% |
| Coupled four-v3 recurrence | 8 | 4.238 ms | 3.888 ms | 8.3% |

The room result is effectively neutral; this does **not** close its C++
performance gap. The independent high-pressure numerical recurrence
benefits materially. It uses decaying coupled state with ordered cross
products, updates and occasional branch work, not a complete physics
engine. The larger five-register variant and a separate live-only
runtime preservation experiment did not offer enough consistent additional
benefit and were not retained.

The room benchmark uses a frozen explicit-vector spelling of the same
previously verified scene (before its later scalar-splat/component-store
source cleanup). Both sides compile the *same* source and render every
previously verified RGB pixel exactly. It does not compare different
source algorithms. [Raw timing and verification receipt](../benchmarks/extra-fp-registers/verification.json).

## Reproduce

```sh
python3 benchmarks/extra-fp-registers/reproduce.py --verify-only
python3 benchmarks/extra-fp-registers/reproduce.py --runs 24 --cpu 5 --cpu 8
python3 cicada.py opt-report benchmarks/extra-fp-registers/coupled.cicada -O3
python3 cicada.py opt-report benchmarks/extra-fp-registers/coupled.cicada -O3 --no-extra-fp-registers
python3 -m unittest discover -s tests -p test_extra_fp_registers.py -v
```

The focused tests cover independent finite binary64 recurrence verification,
packed executable equality, a real interleaved signature beyond both ABI
register classes, live state across allocation/read/write/free/printf,
raw IEEE edge patterns, all rounding and denormal controls, sticky flags,
unmasked invalid/precision traps, deeper scratch demand, and fallback on
non-leaf, specialized SIMD loop, Windows, freestanding and other levels.
