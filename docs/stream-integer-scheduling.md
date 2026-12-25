# Integer stream updates and quotient scheduling

Two improvements to Star Thought's existing native integer backend make
checked numerical streams cheaper without changing Cicada source or packed
encoding. Both are limited to hosted serial Linux x86-64 `-O3`.

## Data-controlled conditional increments

For a single wrapping integer update,

```text
?gust>110{score+=100;}
?flags!=0{score-=25;}
```

the compiler can select either zero or the integer delta with x86 conditional
move, then add the result. The signed comparison still sees the original
operands, even when one is the update target. An unselected zero addition
preserves the exact old 64-bit value, including signed extrema. No floating
point operations, buffer writes, effectful arguments, extra statements,
nonempty else branches or potentially trapping arithmetic are speculated.

The profitability gate is conservative: one comparison input must be
established by a nearby, actually executed checked byte or word read from a
stable loop descriptor (the last 24 statements, without an intervening write
to that input). This selects data-dependent streams rather than predictable
induction conditions. A constant signed 32-bit delta and scalar integer
comparison are required. Memory-backed locals as well as register-backed
locals work; the emitter rejects conflicts with its three volatile scratch
registers.

## Register scheduling around a wide constant quotient

The ordinary integer tree scheduler already handles wrapping adds, subtracts,
multiplies and proved short **nonnegative** reciprocals. A wide constant
quotient or remainder formerly caused the surrounding tree to fall back to
stack-based operand staging because high-product division uses fixed
registers.

A bounded pure integer expression (7–96 nodes) can now execute one such
subtree first and hold the result in R9. Multiple structurally identical
uses may consume that same value. Only positive literal divisors greater
than one are eligible, so neither zero division nor the signed
`INT64_MIN/-1` trap is possible. A separate wide quotient, unknown divisor,
conversion, call, checked load, or any other unproved operation in the
surrounding expression rejects this optimization. A nested unsigned short
reciprocal can still participate when the existing range proof accepts it.

The existing scalar division lowering runs before R9 becomes live. The
remainder of the tree uses its usual pure wrapping arithmetic scheduler,
with R9 excluded from its scratch list. Short unsigned reciprocal emission
consumes only its explicit destination and scratch register; in the
no-scratch remainder case the existing spill path computes the quotient
and subtraction using the destination alone. No calls or other
implicit-register operations execute while the reserved quotient is live.
Results and signed truncation remain exact, including wraparound in the
numerator.

To investigate each change separately:

```sh
python3 cicada.py build input.cicada -O3 --no-branchless-integer-updates -o no-branch
python3 cicada.py build input.cicada -O3 --no-scheduled-quotient-trees -o no-tree
python3 cicada.py opt-report input.cicada -O3
```

Neither change applies to the C backend, Windows, Wasm, GPU kernels or
parallel worker builds.

## Measured results

The [raw receipt](../benchmarks/branchless-integer-updates/verification.json)
contains all 40 randomly ordered measured rounds for each mode on each of
two pinned logical CPUs, four discarded warmup rounds, exact hashes and
the matched C++ build flags. Times are whole-process milliseconds (startup,
file load, allocation, 8 or 12 passes and checksum; no output-file write in
timing), not GPU FPS.

| Workload | CPU | Public parent | Both enabled | Branch only | Quotient only | C++ O3 |
|---|---:|---:|---:|---:|---:|---:|
| Telemetry, 131,072 signed sensor records | 5 | 15.05 | 10.06 | 10.66 | 14.59 | 9.81 |
| same | 8 | 15.75 | 10.79 | 11.30 | 15.44 | 10.36 |
| Exposure scoring, 230,400 RGB pixels | 5 | 15.91 | 12.87 | 13.03 | 16.00 | 8.53 |
| same | 8 | 16.81 | 13.52 | 13.68 | 16.83 | 8.78 |
| Billing calculation, 192,000 signed records | 5 | 15.62 | 15.15 | 15.66 | 15.04 | 10.09 |
| same | 8 | 16.78 | 16.61 | 16.47 | 16.38 | 10.87 |

The telemetry update reduced median process time about **32–33%**, with
78/80 paired wins; the optimized C++ executable was still slightly faster.
The independent exposure image pass, derived from standard channel
brightness/clipping bands on the existing 640×360 scene, used only the
branchless update optimization and took about **19–20% less time** (79/80
paired wins). The separate billing calculation uses only the quotient tree
optimization and includes positive and negative credit remainders. Its
advantage was small: about **2–3%** in median paired samples (53/80 wins).
The additional quotient pass on the telemetry workload improved paired
elapsed by about **6%** relative to the branchless-only build. No general
language-wide speed or AI token saving is implied.

Every result for all three workloads matched independent Python oracles
and C++ exactly. All nine executable builds agreed, including the pinned
public parent, both optimizations disabled, separately enabled, packed
source, native O0 and the C backend. Disabling both yielded executables
byte-identical to the parent. Source and packed input produced the same
native image. The reflective-room renderer, Sobel filter and previous RGB
chroma workload were byte-identical to the parent without any switch.

Reproduce from the repository root (Python 3.12+, Pillow, g++, and the exact
parent checkout at `d182fef384602b077381403fc4964f610c3e73e1`):

```sh
python3 -m unittest discover -s tests -p test_stream_integer_scheduling.py
python3 benchmarks/branchless-integer-updates/verify.py \
  --baseline /path/to/parent --cpu 5 --cpu 8 --runs 40 \
  --output /tmp/stream-integer-scheduling.json
```

Use CPU numbers allowed on the machine, or omit CPU settings to run
correctness validation only.
