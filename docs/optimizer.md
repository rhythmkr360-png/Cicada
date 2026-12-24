# Niral v0.6 optimizer

The native compiler is still independent of C, LLVM, assemblers and linkers.
The optimization passes do not modify persisted source or packed AST. Optimizations operate only
on the verified in-memory tree and emitted machine code. The original
program, stable IDs, digests and binary storage are not altered.

## Optimization levels

| Level | Implemented behavior |
|---|---|
| -O0 | Baseline direct code generation (reference for differential checks) |
| -O1 | Local no-spill operand lowering |
| -O2 | Tree simplification, constant propagation, CSE, dead stores, unused function removal, interval analysis, loop-weighted register assignment, constant division, fused condition branches, loop rotation/countdown, typed integer and floating-point register ABI, direct floating-point operations |
| -O3 (default) | -O2 plus small pure-argument function inlining, counted-loop pair unrolling, and two-lane SSE2 recurrence vectorization, proved byte- and binary64-record SIMD, bounded block inlining, constant-argument recursion specialization, control-flow slot coloring, invariant hoisting, branchless float bounds and short branch relaxation |
| -Os | Tree simplification, CSE, dead stores, unreachable-function removal and smaller local instruction selection; not a full code-size optimizer |

```sh
python niral.py opt-report examples/benchmark.nr
python niral.py opt-report examples/benchmark-simd.nr
python niral.py opt-report examples/benchmark-inline.nr
python niral.py build examples/benchmark.nr -O 3 -o benchmark
```

The report counts optimization events, not exact CPU cycles saved.
Compile-time passes may count transformations in functions later removed.
Backend counts reflect generated reachable functions.

## What changed

### Instruction elimination

Fold compile-time scalar expressions, propagate known constants, simplify
integer identities and short-circuit expressions, remove unreachable
constant branches, detect identical pure expressions in straight-line
code, and eliminate dead stores. A reachability pass removes functions
not needed by the chosen entry point (or test runner). All source remains
in the original .nr/.nb program.

Rules that remove, duplicate or reorder expressions require proof that
observable printing, traps and nontermination are preserved. Calls are
not assumed pure. Division by zero and out-of-range float casts cannot be
dropped simply because their result is unused.

### Register allocation and scheduling

Loop-weighted usage assigns up to five nonvolatile x86-64 registers to
local values; spill slots are allocated only when necessary. Unused
registers can hold frequently needed invariant reciprocal constants.
The entry/exit code preserves nonvolatile registers. Local instruction
scheduling can evaluate a pure leaf after an independent complicated
operand to avoid unnecessary stack traffic. Branches use direct compare
and Jcc where safe, rather than generating boolean temporaries.

This is a conservative local, loop-aware allocator and scheduler, not
full graph coloring or out-of-order processor simulation. v0.4 keeps up to eight frequently used doubles in preserved XMM registers, folds simple memory operations into scalar SSE2 instructions, and v0.5 reuses typed local slots via an interference graph accounting for loop back edges, branch joins, inline returns and deferred call operands.

### Function inlining

At -O3, a small expression-bodied function or a block containing a single
return is eligible if it has no nested calls. Actual argument expressions
must be side-effect-free, terminating and nontrapping; complex expressions
are not duplicated. A second pass inlines nonrecursive block functions within an instruction-tree budget, preserving evaluation order and early returns; read-only variable parameters can alias caller slots. The original implementation is removed only if no
remaining call reaches it. Recursive routines are not inlined.

### Loop optimization and invariant range analysis

The [native integer loop-value pass](loop-invariant-values.md) computes an unchanging arithmetic bound once before each eligible loop. It can also reuse invariant wrapping products in that loop body, without speculating any memory access or trap. Checked spans that already calculate a cursor end are left alone.

[Stable byte-buffer descriptors](eager-buffer-descriptors.md) remove repeated cache-readiness tests from eligible scalar loops. A nontrapping probe before the loop preserves the first failing access, byte/word bounds, byte-store range checks, and argument side effects. Use `--no-eager-buffer-descriptors` for the isolated ablation.

Generic loops rotate the condition to reduce jumps. Simple positive
countdown loops use a direct decrement-and-branch. Small eligible loops
unroll in pairs, handling the last odd iteration separately. Zero and
negative initial counts skip the loop. Return-containing bodies are not
pair-unrolled.

Integer interval analysis tracks exact constants and sound ranges where
arithmetic cannot overflow. It conservatively falls back to the full i64
range when a wrap or unknown value is possible. For flat modulo recurrences
it proposes a bounded invariant, then checks that the initial value and
every candidate update actually satisfy it. Only proved inductive ranges
are used by instruction selection.

Constant positive division uses a signed reciprocal high multiply and
shift, with correct truncation for negative values. Power-of-two divisors
use shifts/masks. An additional mathematical identity enables faster
remainder for a proven nonnegative bounded value n and divisor d=2^k-1:
`(n & d) + (n >> k)` has the same remainder as n. The compiler only uses
this one-fold algorithm if the upper bound on n ensures its folded result
is strictly less than 2*d, so a single conditional subtraction is exact.
Otherwise it uses the general signed path. This is not a hardcoded
benchmark result: any qualifying divisor and proved interval is eligible.

### SIMD (SSE2)

A counted loop can vectorize automatically if its body consists of
exactly two independent recurrences of the same supported scalar
operation, then the countdown decrement. For example:

```
@1(i)d{$1:=0.0;$2:=1.0;~$0>0{$1=$1+0.25;$2=$2+0.5;$0=$0-1;}^$1+$2;}
```

The compiler packs the two states into the low/high 64-bit lanes of XMM0,
the invariant factors into XMM1, and uses one ADDPD in each iteration.
It supports packed double add/subtract/multiply/divide and packed i64
add/subtract. Lane results are extracted at loop exit. Integer wrapping
and per-lane floating evaluation order stay intact.

If one recurrence reads the other state, reads the countdown variable
as a changing factor, invokes a function, contains extra effects or has
a different operation or type, the compiler uses scalar code instead.
There is also a separate [vectorizer for checked byte arrays](packed-byte-records.md):
at native Linux x86-64 `-O3`, a proved loop can process 4, 8 or 16
independent records at once. It emits SSE2 only when it can preserve the
scalar result and any observable traps. Disable it with `--no-packed-bytes`.
A [binary64 record vectorizer](packed-double-records.md) handles flat double arrays and two-field records. It interleaves two iterations without changing arithmetic order and can preserve a serial floating-point sum. Disable it with `--no-packed-doubles`.
These passes are not a general loop vectorizer or an AVX/AVX2 backend. The
[explicit parallel map](native-parallel-map.md) uses threads separately;
these vectorizers do not turn ordinary loops into multithreaded work.

## Verification

The test suite runs original and optimized machine code at different
levels and compares output, exit status and traps. It exercises signed
integer boundaries, random arithmetic/loop programs, scope, call
effects, short-circuit behavior, floating NaN/cast behavior, inlining,
CSE invalidation, wrong-range fallback, paired loops and SIMD
dependency rejection. Tests check that packed x86 machine instructions
(ADDPD and PADDQ) actually occur where expected.

```sh
python -m unittest discover -s tests -v
python benchmark-suite.py --baseline ../Niral-v0.2
```

Optional baseline folder: extract the original Niral-v0.2.zip beside
v0.3, or omit --baseline to compare optimized/baseline v0.3 and C.
The suite compares output before timing, runs 7 alternating trials per
case, and reports median and range. An installed GCC/Clang is optional
for the comparison only; it is not required to compile Niral natively.
Rust is measured only if a Rust compiler is available.

These are narrowly scoped microbenchmarks on Linux x64, not evidence
that Niral is generally faster than optimized C/Rust. The Windows
binary format is inspected but Windows execution remains unverified.

## v0.5 bounded native-only passes

- Specialization clones eligible recursive routines when a call has literal arguments. A cloned function has a shortened private signature; the removed literals become local initialization facts. A per-function and global budget cap code growth. The original source IDs and wire format are untouched.
- Local slot coloring computes backward liveness through structured control flow. Loops are solved to a fixed point. Edges prevent values that must be live together from sharing a slot; the parameter entry copies and delayed register-call operand reads are modeled. Large slot sets conservatively fall back to distinct slots. [At native -O3, differently typed declarations that reuse a numeric ID in disjoint scopes](typed-slot-splitting.md) get independent virtual slots before coloring. This is not full SSA/live-range splitting.
- Native scalar binary64 division by a literal normal signed power of two with a normal exact reciprocal can use a single multiply at -O3. [Eligibility, IEEE tests and timings](exact-floating-scales.md).
- Repeated nontrapping floating-point expressions involving only immutable parameters can be hoisted; FP exception flags are not exposed by Niral.
- Strict literal-bound return patterns use ordered SSE2 min/max with source order chosen to preserve NaN and signed zeros. Pure ordered comparisons can reverse sides to avoid a parity branch. In-place floating destinations require proof the old target is not read after being overwritten.
- Internal jumps shrink from a rel32 to rel8 encoding where displacement fits. Jumps to the next instruction can disappear. Relocation offsets are updated before aligned floating constants are appended.
- XMM locals are saved across external runtime calls according to the OS ABI.

Benchmarks and their trade-offs: [v0.5 3D report](v0.5-3d.md).

## v0.6 runtime effects

Runtime reads, writes, allocation, file I/O and literal-buffer creation are intentionally treated as effectful (never pure or CSE candidates). The existing scalar optimization/codegen remains byte-identical on the two 3D workloads.
