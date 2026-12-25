# Experimental machine CFG raw-value propagation and dead writes

The prior [machine copy coalescer](machine-copy-coalescing.md) assigns and retargets physical register webs after the existing typed emitter. This separate opt-in stage simplifies the machine graph **before** that allocator, and can also run independently. It removes redundant raw moves and private-frame stores, folds a register operand only when it is proven equal to the original machine word, and eliminates dead nontrapping writes. It is not a floating arithmetic common-subexpression pass or fast-math option.

```sh
python3 cicada.py build program.cicada -O3 --machine-value-dce -o program
python3 cicada.py opt-report program.cicada -O3 --machine-value-dce
# Optional combination with the earlier experiment:
python3 cicada.py build program.cicada -O3 --machine-value-dce --machine-spill-allocation -o program
```

The default compiler and previous allocator flag retain their existing behavior. This flag is restricted to the ordinary typed Linux x86-64 O3 backend, with the existing freestanding, lower-optimization, Windows, GPU, foreign-call and actual admitted-parallel gates; the C backend rejects the native-only flag.

## Machine proof

A forward must-equality partition represents the **current** raw 64-bit values in GPRs, low and upper XMM lanes, canonical private-frame words and immutable literal bit patterns. It is a relation between locations, not a lexical variable name or static definition ID. The same instruction can execute with different values on every loop iteration. For example, if two different predecessors each store a different value into the same frame word and leave a copy of that value in the same XMM register, their common relation can survive the join, even though the specific values differ. If one predecessor lacks the equality, the relation disappears.

Every normal incoming edge is intersected, including loop backedges. Exact raw moves, full-width frame loads and stores, immutable literal loads, and XMM/GPR bit transfers propagate equality; a defining operation kills the old relation. Partial integer writes kill full-word identities. Unsupported instructions and calls conservatively invalidate physical and frame identities, and arbitrary pointer/partial frame effects invalidate potentially aliased words. Only the existing explicitly checked heap paths use known non-alias frame effects. No assumption is made from a location's textual name or repeated floating computation.

The first rewrite stage preserves all physical lane values. It can remove identical copies/stores/literal loads, or replace a proven repeated stack load with the appropriate register bit move. The upper zero of memory MOVSD is reproduced exactly, even for a signaling NaN payload or signed zero. Exact scalar FP arithmetic and comparisons retain their instructions and operand order; only a proven equal raw memory operand is replaced with a register. Full-width integer memory compare/arithmetic operand folding retains the exact opcode, register field, immediate, direction and flags, changing only an established direct frame address to a register carrying identical bits.

The second stage runs backward demand analysis on the rewritten graph. It removes dead nontrapping bit moves and stores to the private frame, including chains that only feed another dead move. If an upper-zeroing copy's upper lane is dead, a full register move or identity can replace it. Arithmetic and comparisons are retained even when their value is dead, because they may trap or update FP status flags. Unknown accesses conservatively demand frame words. Explicitly recorded eliminated RIP literal loads drop their own relocations, and unchanged branch/fixup positions are remapped by the existing machine patcher before branch relaxation.

The pass is bounded and independent of the optional physical allocator's later budget. It deliberately does not infer branch outcomes, remove repeated bounds checks by guessing, or rename arbitrary packed or unmodeled instructions. The underlying general technique is forward copy/value equalities and backwards dead-code/dataflow analysis, also used in industrial compilers; this implementation is independent and operates on Star Thought's actual emitted machine effect records.

## Verified results

See [the benchmark reproducer and receipt](../benchmarks/machine-value-dce/). Pinned parent: `18dfcb552c5febdaa6cc524922785e0d892e0a51`.

```sh
python3 benchmarks/machine-value-dce/verify.py \
  --baseline /path/to/checkout-at-18dfcb552c5febdaa6cc524922785e0d892e0a51 \
  --output /tmp/machine-value-verification.json --cpu 5 --cpu 8 --rounds 16
python3 -m unittest discover -s tests -p 'test_machine*py' -v
```

Matched six-view 320×200 fused reflective-room renderer, same algorithm/prebuilt visibility map; 16 paired randomized measured rounds per CPU after 2 warmups. All **768,000 RGB pixels** (12 camera/light cases) match the independent original C oracle, default, old opt-in and combined mode. Final checksum and source/packed compilation are exact. Timing is the whole checksum-only process divided by six, including startup/map read.

| CPU | Default | Earlier allocator | Value DCE | Combined | GCC C17 |
|---|---:|---:|---:|---:|---:|
| 5 | 16.870 ms/frame | 16.934 | 16.559 | 16.671 | 14.735 |
| 8 | 15.930 ms/frame | 16.101 | 15.805 | 15.903 | 14.078 |

Value-only median elapsed time was 0.8–1.8% lower than default (21/32 paired wins). GCC remains faster. This is a small observed improvement, not a robust broad optimization or a two-times-C result.

The actual emitted machine body disassembly for `fn:0` (all static paths, including startup/cold/finish; not dynamic instruction counts) changed:

| Static count | Default | Value DCE | Combined |
|---|---:|---:|---:|
| Instructions | 4,245 | 3,919 | 3,906 |
| Stack-memory operand instructions | 1,407 | 1,088 | 1,074 |
| Stack MOVSD | 1,033 | 788 | 778 |
| Scalar binary64 arithmetic | 630 | 630 | 630 |
| Function bytes | 24,385 | 21,739 | 21,593 |

The value pass changed 377 original instructions, including 137 identical XMM frame stores, 110 dead raw bit moves, 11 FP memory operand folds, 30 GP load forwards, 23 identical GP copies, 15 identical GP loads, ten identical GP frame stores, and three GP memory operand folds. The source/compiler report includes a natural-loop depth heuristic for weighted changes/removals (not measured execution frequency). The static frame-memory reduction of roughly 22.7% does not translate into the same runtime saving: cold/static paths and the remaining arithmetic, memory/control flow and front-end behavior still matter. No hardware counters were collected.

Other existing real numerical workloads, unchanged sources:

| Workload (whole-process ms) | CPU | Default | Earlier allocator | Value DCE | Combined | C++ |
|---|---:|---:|---:|---:|---:|---:|
| Four-epoch SGD, batch 256 | 5 | 6.560 | 6.721 | 6.621 | 6.332 | 7.833 |
| Four-epoch SGD, batch 256 | 8 | 6.239 | 6.285 | 6.311 | 6.111 | 7.545 |
| Particle update, eight passes | 5 | 13.667 | 13.542 | 13.966 | 13.649 | 13.082 |
| Particle update, eight passes | 8 | 12.526 | 12.494 | 12.365 | 12.906 | 12.667 |
| Diffusion, eight passes | 5 | 6.589 | 6.879 | 6.431 | 6.433 | 5.939 |
| Diffusion, eight passes | 8 | 5.730 | 6.596 | 6.374 | 5.934 | 5.874 |

Tuned C++ tile-8 training was 6.025 / 5.634 ms on CPU5/8. All **19,604** training binary64 outputs, **524,288** particle doubles, and **228,404** diffusion doubles matched independent exact oracles. The 60,000-step vector dynamics benchmark also matched all **360,006** diagnostic state/sum values, as well as all six final values on each timed run; whole-process timing was markedly bimodal (roughly one or two milliseconds even for C++ and default), so the raw receipt retains those runs without drawing a reliable speed conclusion. No robust cross-workload default improvement.

Focused tests include actual executed branch joins that do and do not preserve equality, loop backedges and a dead frame chain, arbitrary pointer alias and full/partial integer writes, integer folded memory operand condition flags, exact RIP relocation removal, signaling NaN/denormal/signed-zero moves, live upper lanes, and discarded-result FP exception flags. Established alias/wrapping, all MXCSR rounding/DAZ/FTZ, unmasked SIGFPE-before-buffer-fault, source/packed, C/Windows/freestanding/lower-optimization, inactive worker and actual admitted-parallel tests also pass with the flag. The final default, value and combined images for all five timed workloads reproduce byte-for-byte against the receipt.

The new stage stays opt-in. Future work can add proof-derived integer condition facts and broader virtual-register allocation; the current work does not claim those capabilities.
