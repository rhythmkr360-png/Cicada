# Persistent SSE2 for independent binary64 local lanes

Star Thought can now pack independent scalarized local vector arithmetic
into baseline SSE2 registers and keep the packed state across a counted
loop. This is actual packed binary64 arithmetic, not just the earlier
[pressure-aware scalar register allocation](extra-fp-registers.md).

The matcher analyzes ordinary checked, slot-colored ASTs. It knows no
vector-source syntax, benchmark function names, or special workload
operations, so source and packed files compile identically.

## How it works

For suitable straight-line counted loops, adjacent matching scalar
assignments form two separate SIMD lanes. For example, the compiler can
recognize the scalarized form of:

```text
p:=v4(0.12,-0.37,0.81,-0.55);
v:=v4(0.07,0.91,-0.5,0.32);
goal:=v4(-0.88,0.19,0.43,0.22);
for j in rounds {
 v=v*0.9997+(goal-p)*0.00037;
 p=p+v*0.0125;
}
```

Two independent coordinates are stored in each packed XMM value.
Two pairs cover the four positions and two pairs cover their velocities.
The compiler schedules subsequent temporary values with conservative
backward scalar liveness, even when ordinary slot coloring reuses a
temporary slot with a different partner. The packed loop performs the
same binary64 operations in the same order **within each coordinate**;
there are no horizontal sums, reassociation, contraction or fused
multiply-add.

- Hosted Linux x86-64 -O3 only, no AVX requirement.
- The induction is a signed integer local with a pure stable exclusive
  upper bound and a single unconditional unit increment at the beginning
  or end. A zero-trip loop touches no floating state. Fewer than four
  trips take the scalar path; the positive trip difference is safely
  compared unsigned after the original signed bound test.
- The loop contains only ordered paired d declarations/assignments and
  the induction update. Pair expression shapes must match and use
  binary64 addition, subtraction, multiplication, division, square root
  or unary sign negation. Literals can form packed constants; stable
  scalar source leaves can be gathered/broadcast once. Two exact
  power-of-two divisions use the same exact reciprocal multiplication
  as the scalar backend; a single eligible literal division with a
  differently treated lane is rejected.
- Neither calls nor memory operations, observable effects, branches,
  index-dependent floating calculations, unpaired stores, or lane
  dependencies are admitted. In particular, a second assignment that
  reads the first assignment's new destination cannot be packed as if
  both observed the old state.
- Loop-carried variables must form consistent ordered pairs. Reused
  temporary slots may form different pairs only after the old values'
  liveness permits it. All final written scalar slots are restored from
  their exact packed bits, including final temporary slots; no guessed
  live-out omission. The actual packed values live only in volatile
  scratch registers during the call-free loop. High private scalar
  registers retain their existing low-binary64 preservation convention.
- A bounded planner admits at most 12 written scalar slots and six
  persistent value registers, with two additional scratch XMMs. It
  checks a conservative expression depth/operation budget and rejects
  conflicting pair identities or register pressure.
- The original scalar implementation is retained as a fallback.
  Before any packed arithmetic, a read-only MXCSR guard requires all
  floating exceptions masked. Masked sticky flags accumulate over the
  same arithmetic operations with no intermediate observation; the
  selected rounding and denormal controls remain unchanged.
  In unmasked environments the original ordered scalar loop runs, so
  the first synchronous floating exception is preserved.
- The earlier low-XMM scalar register borrowing selector leaves the
  full scratch set available when this exact loop plan is eligible.
  Other functions and specialized packed-array/dot/row emitters are
  unchanged; disabling this optimization restores the previous
  independent register selector.

The pass is deliberately narrow, not general-purpose vectorization of
arbitrary branches or cross products. Use
`--no-local-lane-simd` on native build/run/test/opt-report.
The counters `local_lane_simd_loops`, `local_lane_simd_operations`
and `local_lane_simd_width` describe the emitted packed loop.

## Matched measured result

The [four-coordinate damped spring simulation](../benchmarks/local-lane-simd/springs.cicada)
does 400,000 steps. The accepted loop executes 12 two-lane packed
arithmetic operations per step instead of 24 corresponding scalar
operations. All eight final printed binary64 coordinates are identical
between the previous Cicada native executable, the packed executable,
and a separately authored C++ implementation with the same equations
and operation order. C++ is compiled at `-O3 -fno-fast-math -ffp-contract=off`
and also uses packed SSE2 instructions.

48 interleaved runs per pinned CPU, process startup included:

| CPU | Previous native | Packed native | C++ | Elapsed reduction |
|---|---:|---:|---:|---:|
| 5 | 4.501 ms | 3.750 ms | 3.767 ms | 16.7% |
| 8 | 4.492 ms | 3.664 ms | 3.677 ms | 18.4% |

The new Cicada implementation effectively ties C++ on this exact
workload. This does not establish universal C++ performance parity.
The prior reflective-room and branched four-v3 coupled recurrence do
not match this straight-line local-lane rule and retain their previous
generated code. The integrated compiler also includes the separate private ABI preservation repair. All three spring executables are byte-identical to the measured builds; the integrated room and coupled executables are byte-identical to the previous public compiler. [Exact source, binary hashes and raw timing receipt](../benchmarks/local-lane-simd/verification.json).

## Reproduce

```sh
python3 benchmarks/local-lane-simd/reproduce.py --verify-only
python3 benchmarks/local-lane-simd/reproduce.py --runs 48 --cpu 5 --cpu 8
python3 cicada.py opt-report benchmarks/local-lane-simd/springs.cicada -O3
python3 cicada.py opt-report benchmarks/local-lane-simd/springs.cicada -O3 --no-local-lane-simd
python3 -m unittest discover -s tests -p test_local_lane_simd.py -v
```

Focused verification includes raw signed zeros, infinities, subnormals,
quiet and signaling NaNs, arbitrary payloads, all four rounding modes
and both denormal-control configurations, cumulative sticky flags,
unmasked first-invalid/precision exception codes, zero/short/negative
trip starts and signed64 endpoint limits, packed binary equality,
failed dependence/shape/scale proofs, old specialized-loop controls,
independent Python scalar recurrence, and actual C++ output equality.
