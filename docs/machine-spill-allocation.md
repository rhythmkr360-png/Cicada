# Experimental physical register allocation: machine spill webs

Star Thought's existing allocator compacts typed local slots using source
control-flow interference, then gives the hottest compacted slots fixed
physical registers for the function. The [matched C room assembly audit](c-codegen-audit.md)
showed why that is not sufficient: GCC used far fewer frame memory operations
and moves in the same reflective-room algorithm.

This milestone is an **opt-in compiler architecture experiment**, not a new
default performance optimization. It builds a machine-level control-flow
graph and allocates *reaching-definition webs* of emitted scalar stack spills
to physical registers. A web is a set of definitions and their connected
uses. A join can unify different reaching definitions of the same frame word,
and a backedge can keep a register value across iterations. This is a small
independent implementation of the idea of allocating physical live ranges,
not a port of GCC's allocator. See the [GCC IRA and reload design](https://gcc.gnu.org/onlinedocs/gccint/RTL-passes.html)
and the [LLVM greedy register allocator's live-range splitting](https://blog.llvm.org/2011/09/greedy-register-allocation-in-llvm-30.html).

## Try it

```sh
python3 cicada.py build program.cicada -O3 --machine-spill-allocation -o program
python3 cicada.py opt-report program.cicada -O3 --machine-spill-allocation
```

The pass is disabled by default, and available for ordinary Linux x86-64
O3 typed-native functions. It does not alter source/packed formats, the
runtime ABI, or operation semantics. Windows, freestanding, lower
optimization levels, GPU host programs, native foreign adapters/modules,
x21/x22/x23 programs, and actually admitted parallel record callbacks
retain the old emitter. The C backend rejects the native-only option.
An inactive worker request alone does not disable the pass.

## Current mechanism

1. The typed emitter records complete machine instructions with XMM reads,
   definitions, frame word reads and writes, including exact scalar loads,
   stores, arithmetic, comparisons, raw bit moves, and checked runtime heap
   operations. A conservative GP instruction allowlist labels exact
   register-only effects or direct frame-word accesses. Unsupported byte
   spans are opaque barriers; no resynchronization at guessed instruction
   offsets. Explicit checked heap metadata prevents an arbitrary pointer
   access from being assumed independent of the frame.
2. The pass constructs machine basic blocks from emitted labels, conditional
   and unconditional branches, terminating return/UD2 and known trap edges.
   Backward dataflow solves physical XMM and frame liveness. Low and upper
   XMM lanes are accounted for, and unknown instructions conservatively
   prevent reuse. It computes forward reaching definitions for frame words,
   unifying definitions at joins when they reach the same floating read.
3. Unknown incoming definitions or unsupported frame consumption keep
   canonical memory. Non-escaping webs can remove their stores entirely;
   selected escaping webs may retain original write-through stores.
   An interference check against the actual used physical registers and
   already allocated webs selects a non-conflicting register. Different
   noninterfering webs can reuse the same physical register. All reaching
   definitions in an allocated web use the same register; no unproved
   value is assumed at a CFG join. This is not yet arbitrary edge-move
   reconciliation or a general recoloring of the original fixed registers.
4. Only recorded scalar frame SSE instructions are replaced. Scalar
   register copies preserve unrelated high lanes; a memory MOVSD load
   becomes MOVQ when needed to reproduce upper-lane zeroing. All arithmetic,
   comparisons, heap accesses, calls, and traps remain in original order.
   Branch/label and RIP-relative relocation positions are updated before
   the existing branch relaxation pass. Work is bounded; unknown effects
   or exceeded budgets fall back.

The pass deliberately uses the canonical frame as reconciliation for
unproved paths. It is **not a full machine virtual-register backend**:
source-level coloring and globally assigned local registers still happen
first, and their long live-through values constrain available registers.
Full virtual-register instruction selection, a register-class-aware
allocator for both GPR and SSE, live-range splitting with explicit edge moves,
a spill-cost model weighted by loop executions and hardware latency, and
coalescing already-assigned physical values remain important next steps.
The allocator is not tied to any renderer, neural network, or benchmark
name.

## Verified results, not a speedup claim

See [the reproducibility harness and raw receipt](../benchmarks/machine-spill-allocation/).
All tests use the same pre-existing source and algorithms.

```sh
python3 benchmarks/machine-spill-allocation/verify.py \
  --baseline /path/to/checkout-at-3eb8d8fab3c4250259c1b7b21a2d1205f6521d77 \
  --output /tmp/machine-spill-verification.json --cpu 5 --cpu 8 --rounds 16
python3 -m unittest discover -s tests -p test_machine_spill_allocation.py -v
```

The fused 320×200 reflective-room renderer uses the same prebuilt 24,608-byte
visibility map, 6 cameras and four reflection bounces. The allocator discovers
695 actual machine CFG blocks and 52 eligible candidate reaching-definition
webs. Nine webs are allocated, removing 18 static frame-memory operations;
none of the selected room webs spans multiple blocks. Across 12 camera/light
scenarios, all **768,000 RGB pixels** are byte-identical to the original
independent C oracle and to the old default compiler. Source and packed
builds are byte-identical. Paired six-frame process timing, two warmups,
16 randomized paired repeats on each CPU:

| CPU | Existing Star Thought | Opt-in | Optimized GCC C17 |
| --- | ---: | ---: | ---: |
| 5 | 16.631 ms/frame | 17.854 | 14.798 |
| 8 | 17.804 ms/frame | 19.177 | 15.709 |

The opt-in renderer is **7.3–7.7% slower on this run**, not faster. A lower
static stack instruction count is not automatically a lower dynamic cost:
extra scalar moves may worsen dependency chains and front-end/alignment
behavior. This benchmark does not establish the cause. The experiment does
not change the rendering source or bypass strict binary64 checks.

An independent four-epoch 128→64→8 strict binary64 neural training step
(batch 256) allocates two machine webs and one spans a CFG edge, removing
four static memory operations. Every updated parameter, gradient, loss and
prediction equals the existing independent oracle. Same whole-process
measurement (including inputs, outputs and startup), not just kernel time:

| CPU | Existing Star Thought | Opt-in | GCC C++17 | Tuned C++17 tile-8 |
| --- | ---: | ---: | ---: | ---: |
| 5 | 6.719 ms | 6.716 | 7.950 | 6.076 |
| 8 | 7.506 ms | 6.939 | 8.469 | 6.380 |

Mixed timing, no robust overall performance improvement. The prior default
remains the recommended build. The useful result is the executable
machine-level allocation and conservative join/loop machinery, not C/C++
parity or the aspirational twice-C target.

The targeted tests include executed allocated join and loop-backedge machine
functions; canonical frame escape; scalar vs upper-lane copy semantics;
raw signaling NaN/subnormal/signed-zero words on an allocated join; packed
source identity; actual admitted parallel and inactive worker controls;
lower optimization/Windows/freestanding gates; checked overlapping and
distinct buffer handles, signed wrapping offsets, zero-trip and invalid
accesses, MXCSR rounding modes and DAZ/FTZ, sticky status and the exact
SIGFPE-before-invalid-buffer trap order with the flag enabled. The broader
alias/fenv fixtures are coverage of the pass's fallback as well as the
successful graph analysis, not a claim every fixture selects a web.
