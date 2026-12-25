# GCC versus Star Thought: what still separates their ray-rendering code?

This audit compares **the same fused-light reflective room** published in [the previous benchmark](unnormalized-lighting.md). Both implementations trace the same six camera positions at 320×200, consume the same 24,608-byte precomputed visibility map, evaluate the same source-level lighting equations, and time checksum-only rendering. The optimized native compiler is GCC 14.2 for C17 and Star Thought for Cicada. This is not a comparison against an intentionally slowed C program.

The earlier benchmark verified full RGB equality across 24 camera/resolution/light-position cases. No renderer, language or compiler behaviour changes are included in this audit.

## What the machine code shows

Disassemble **GCC's actual `main`** and **Star Thought's actual native `fn:0`**. The fused render loop is inlined into each large function. Do not count all the other functions in the C translation unit (it includes an older cache builder and legacy renderer).

| Static instruction category | GCC main | Star Thought fn:0 |
|---|---:|---:|
| All instructions | 2,011 | 4,245 |
| Stack-memory operand instructions | 362 | 1,407 |
| Stack MOVSD (binary64 scalar move) | 152 | 1,033 |
| XMM-to-XMM register-copy instructions | 153 | 336 |
| Scalar FP arithmetic instructions | 466 | 630 |
| Packed binary64 FP arithmetic | **0** | **0** |
| Conditional branches | 163 | 393 |
| Unconditional jumps | 53 | 103 |
| Scalar divisions | 26 | 44 |
| Scalar square roots | 10 | 19 |

These are **static all-path counts**, not executed instructions per pixel, not measured cache misses, and not a speedup estimate. Both regions include startup, cold/error paths, different unrolling decisions, ABI saves and checks. The script counts stack memory operands using RSP in GCC's default frame-pointer-omitted build (RBP as well in its forced-frame-pointer ablation), and RBP/RSP in Star Thought. Address calculation LEA instructions are excluded. Actual instruction execution matters more than counting all possible paths.

The concrete difference is visible in the assembly. For example, GCC's expanded half-vector calculation keeps its immediate intermediate in XMM registers and uses scalar instructions resembling:

```asm
movapd %xmm5, %xmm10
subsd  %xmm8, %xmm10
movapd %xmm5, %xmm8
addsd  %xmm5, %xmm8
mulsd  %xmm10, %xmm8
```

By contrast, Star Thought's own function contains frame-to-frame materialization sequences such as this one after a normalization block (machine offsets `0x5953..0x5979` in this pinned build):

```asm
movsd -0x90(%rbp), %xmm0
movsd %xmm0, -0x48(%rbp)
movsd -0x98(%rbp), %xmm0
movsd %xmm0, -0x50(%rbp)
movsd -0xa0(%rbp), %xmm0
movsd %xmm0, -0x58(%rbp)
```

The examples are illustrations of allocation/codegen in the same render, not one-to-one disassemblies of the same source expression. The full assembly and labels can be recreated by the script. No protected C compiler code is copied into Star Thought.

### The key architectural gap: physical register allocation

Star Thought already constructs a control-flow interference graph, including inline continuations and loop backedges. It first merges local IDs into shared, type-compatible local slots (`slot_reuse.py`), then ranks those colors and reserves five general-purpose and up to twelve FP registers across the function (`typed_x64.py`). Everything which does not fit is represented in the frame. The room reports 8,385 interference edges, 150 reused local slots, 12 allocated floating registers, and an additional four volatile local registers beyond the eight-high-register basic allocation. These are compiler counters, not runtime event counts.

GCC's mature optimization/RTL pipeline instead tracks physical register interference and preferences at the level of live ranges and allocation regions, splits ranges and inserts spills/reloads where demand requires them, coalesces copies, and rewrites actual instructions for the target register constraints. The relevant GCC mechanisms are described in its [optimization options](https://gcc.gnu.org/onlinedocs/gcc/Optimize-Options.html) and [RTL passes](https://gcc.gnu.org/onlinedocs/gccint/RTL-passes.html).

Star Thought's allocator currently chooses the physical locations after global slot coloring. It does not yet have a general physical live-range allocator that assigns a register during just the hot portion of a value's lifetime, changes that allocation around a join, and emits the needed predecessor-edge moves/reloads. That distinction helps explain the redundant copies and stack-heavy code seen here. Turning off the existing borrowing of four volatile FP locals provides a useful control: rendering actually slows, even though static stack-memory instruction counts go down (partly because fewer local registers need preservation in cold calls). This is another reason not to optimize blindly for total instruction counts.

There is also a semantic difference: Cicada retains defined wrapping integer arithmetic, checked byte-handle/bounds access and checked double-to-integer conversion. C's raw array access and undefined out-of-range operations permit assumptions not available to Cicada. The C implementation has validated its visibility-map format and scene range, whereas Cicada's low-level runtime still checks its access language semantics. These checks merit proven elimination, not disabling safety.

## Timed ablations

Twelve randomized paired process rounds, two warmups, on each pinned CPU. Median external wall time per six-camera process divided by six; includes startup, map load and checksum output. Every process produces the previously verified complete checksum stream for all six cameras. The full-pixel oracle is available from the preceding fused lighting benchmark; these audit ablations do not claim a new full-image proof for every optimizer flag.

| Compiler configuration | CPU 5 ms/frame | CPU 8 ms/frame |
|---|---:|---:|
| GCC default -O3 | 14.82 | 14.24 |
| GCC tree vectorization disabled | 14.76 | 14.99 |
| GCC forced frame pointer | 14.52 | 14.21 |
| GCC post-reload scheduling disabled | 14.72 | 14.42 |
| Star Thought default -O3 | 16.66 | 16.27 |
| Star Thought eight FP local registers | 17.64 | 17.15 |
| Star Thought typed-slot split disabled | 16.76 | 16.02 |

In this particular renderer, the two default C runs still take less time: Cicada is approximately 12–14% longer. GCC's vectorization ablation leaves all static main instruction-category counts unchanged, and timing is mixed between processors; it does **not** support saying SIMD explains the current room gap. The other GCC flag controls also leave these instruction category counts unchanged and show only small/mixed timing differences on this scene. They do not prove those optimizations are generally unimportant.

SIMD **does** matter for other calculations. The prior [checked affine stream comparison](affine-streams.md) showed GCC basic-block SLP in the particle integration case and a materially slower GCC particle runtime with tree vectorization disabled. Star Thought has dedicated packed array/reduction and local-lane SIMD passes, but not GCC's breadth of generic, cost-model-driven superword vectorization. That should remain a separate compiler priority, not an excuse for the scalar room result.

## Experiments tried but not adopted

The following internal trials used the same pinned tree, six-camera checksum render, and paired preliminary timings (typically 12 rounds on CPUs 5 and 8). They were experimental, **not** a new compiler release, and no experimental patch is in this repository.

- **Machine-level FP value forwarding:** raw bit-copy tracking across contiguous scalar instructions found four frame-load replacements, eleven register operand forwards, ten redundant register copies and seven redundant loads. Room elapsed-time change approximately 0–0.6%; rejected.
- **Declaration lifetime splitting:** reaching-definition analysis separated 117 independent same-type floating declarations created by repeated inlining/small-loop cloning. Feeding those independent declarations into the existing graph-coloring/global ranking system changed the allocation, but the room was about 9% slower. Splitting alone is not a full physical allocator; rejected.
- **Borrowing more volatile FP registers:** raising the register allocation to 13 or 14 local XMMs while permitting more expression spills was neutral/slower (14 local regs increased measured compiler expression-spill sites from 5 to 43); rejected.
- **Liveness-guided structured-region register loans:** trial selected five regions with 13 loans (rough cost estimate of 53 frame references saved), then six regions with 18 loans (71 estimated). Results were mixed between processors, approximately 0–2% rather than a robust gain; rejected.
- **Post-inline copy propagation:** 51 scalar references were forwarded and 30 dead copy assignments removed, reducing the interference graph from 8,385 edges to 7,709. The room's roughly 1–1.5% improvement was not strong enough to justify shipping a broadly applicable optimizer change without more evaluation; rejected.
- **Inlined tail-result fallthrough/direct destination:** removed 58 terminal jump/trap sequences and 18 explicit result transfers; measured mixed results (roughly neutral to 1.7% faster), rejected.

These preliminary trials verified the six existing checksums, not all possible FP/fenv/effect/alias/concurrency cases. They are evidence about profitability, not releases or claims of semantic equivalence. The final audit compiles the unchanged public compiler for all measurements.

### Prioritized implementation direction

1. Build a small native **machine-IR/CFG** representation that records physical-register uses/definitions, effects, and branch predecessors. Separate source slot coloring from physical liveness at machine instruction boundaries.
2. Implement **physical live-range allocation** with spill/reload placement and coalescing of equal-value copies at CFG edges. Use weighted hot-block costs or a conservative loop weighting, and reuse registers in non-overlapping scopes; only materialize frame values when needed. Start on scalar x64, prove the ABI, returns and all paths, retain a switchable old backend and exact output/fenv/trap regression suite.
3. Add reusable **range/check elimination** where machine addresses can be safely proven over a region, with fallback preserving first-fault order. Then evaluate late address/copy scheduling over the resulting register assignment rather than layer more source-specific heuristics onto the old allocator.
4. Add **general SLP** on independent scalar DAGs when precise FP behaviour permits and a cost model predicts a gain. Check unmasked exceptions, NaN/rounding behaviour, and tails. The ray-room benchmark should be one target, not the only workload.

This is a concrete engineering direction rather than a promise of performance parity. A useful compiler release must preserve exact results and demonstrate measured improvements on multiple independent workloads. The renderer's earlier math/visibility improvements remain intact; this audit does not imply that twofold optimized-C performance has been achieved.

## Reproduce

```sh
python3 benchmarks/c-codegen-audit/inspect.py \
  --output /tmp/c-codegen-audit.json --assembly /tmp/codegen-assembly \
  --cpu 5 --cpu 8 --rounds 12
```

Choose CPU IDs available locally; omit CPU arguments to generate the machine code counts and verify checksums without timings. Requires Linux x64, Python, GCC and GNU objdump. The native wrapper captures the existing assembler's finalized bytes and labels and checks the generated executable against the ordinary uninstrumented build. The compiler source is not modified by the audit script. The optional assembly directory contains the actual disassembly, GCC verbose assembly and vectorizer report, not generated examples or screenshots.

[Complete machine-count and raw timing receipt](../benchmarks/c-codegen-audit/verification.json) · [previous exact fused-room renderer benchmark](unnormalized-lighting.md).
