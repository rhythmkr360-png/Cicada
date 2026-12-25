# Physical producer retargeting and weighted copy coalescing

This improves the existing **opt-in** [machine spill web allocator](machine-spill-allocation.md), without changing the recommended default compiler. The earlier experiment reduced frame traffic but was 7% slower on the reflective-room benchmark; the new implementation makes physical register assignments at their actual reaching definitions, eliminating redundant copies, and uses machine natural-loop weights to choose opportunities.

## What the earlier experiment actually did

The pinned earlier compiler (`c446ab3ea08c65454204a29f3a703b6f32eca424`) selected nine spill webs in the unchanged fused room. Each replaced two stack instructions, not necessarily two instructions of dynamic work.

Exploratory paired ablations individually selected each of the nine legacy webs. Five were close together at pre-relaxation machine offsets 10,474–10,627; each alone was slower on both cores. Four later webs at offsets 14,516–14,613 had mixed/negligible effects. Original replacements included scalar register MOVSD (upper-lane merge) followed by MOVQ or register arithmetic. Example:

```asm
; legacy frame spill
movsd  [rbp-544], xmm0
; ...
movsd  xmm0, [rbp-544]

; legacy opt-in register promotion
movsd  xmm1, xmm0
; ...
movq   xmm0, xmm1
```

Reducing stack references in this way does not eliminate the producer copy or improve the dependency chain by itself. A separate legacy ablation padded every replacement to its exact earlier byte length, preserving layout through branch relaxation: CPU5 default 16.040, legacy 17.261, padded legacy 17.564 ms/frame; CPU8 default 16.143, legacy 17.136, padded legacy 17.172. Padding did not recover the loss. These measurements argue against **simple byte-offset shift as a sufficient explanation**. They do not identify the precise front-end/port/latency cause, and NOPs themselves have a cost. We did not collect hardware performance-counter data.

The original individual-web and padded samples, instruction bytes, and a reproducer are in [the benchmark directory](../benchmarks/machine-copy-coalescing/). These are retrospective diagnostic ablations, not the final performance comparison.

## New machine allocator stage

The implementation independently follows the broad ideas of regional physical allocation / live range splitting described by [GCC's IRA](https://gcc.gnu.org/onlinedocs/gccint/RTL-passes.html) and [LLVM's greedy register allocator](https://blog.llvm.org/2011/09/greedy-register-allocation-in-llvm-30.html).

- **Natural-loop weighted cost.** Dominator analysis over the actual emitted CFG identifies natural loops and assigns static depth weights (8 per nesting level, capped at 4096). The cost proxy rewards eliminated instructions and memory traffic and penalizes added copies and scalar upper-lane merges. It considers every available physical register, rather than only preferring the endpoint of the statically largest web. Weights are not observed instruction counts or hardware timing predictions.
- **Physical value identity.** If every reaching spill definition already reads the same physical register, and no intervening low-lane write invalidates that identity, ordinary reads of that physical register can coexist with the web. Unknown effects, conflicting allocations or invalidating writes disallow the coalescing.
- **Producer retargeting.** Instead of storing the result of an SSE producer into a stack word or copying it into a new register, rewrite the actual two-address reaching producer chain to compute directly into its allocated register. Root copies from the destination can become identities, allowing an in-place update. A chain may cross a proven sole-normal-successor CFG edge; at a join all predecessor chains must be proven and retargeted. Side exits, cycles, live-in values without a producer, use of the old destination before its replacement, overlapping live ranges/other extended producers, opaque instructions, and incompatible upper-lane uses retain the original code. Work has explicit bounds. Original arithmetic and operand order are unchanged.
- **Original physical-copy coalescing.** Apply the same producer retargeting to already emitted XMM register copies (without needing a spilled local). This is machine use/definition-based, not a new ranking of source-level slots or a raw byte peephole.
- **Demanded lanes.** Liveness through an explicitly recorded pure register copy propagates only destination lanes later used; no arithmetic or comparison use is eliminated merely because the result is dead. Full MOVAPD copies are legal only if the destination upper lane is dead; otherwise preserve the original high lane or zero it as required by memory MOVSD. No reassociation, reciprocal approximation, relaxed rounding, extra heap operation, or removed check. Same-length recorded RIP-relative operand retargets retain the exact relocation position and bytes. All other relocation/label overlap is rejected.

For the same fused room, static allocator results are now 9 allocated spill webs, 18 frame memory operations removed, **5 producers retargeted directly and 15 original physical copies coalesced**, with zero newly inserted scalar merge copies. Four natural loops are recognized. No selected room web/producer spans a cross-block edge; executable machine-level tests exercise true cross-block predecessor joins and loop web liveness. This still is not a full virtual-register backend or arbitrary edge-move allocator.

## Reproduce

```sh
python3 cicada.py build program.cicada -O3 --machine-spill-allocation -o program
python3 cicada.py opt-report program.cicada -O3 --machine-spill-allocation
python3 benchmarks/machine-copy-coalescing/verify.py \
  --baseline /path/to/checkout-at-c446ab3ea08c65454204a29f3a703b6f32eca424 \
  --output /tmp/machine-copy-verification.json --cpu 5 --cpu 8 --rounds 20
python3 benchmarks/machine-copy-coalescing/legacy_ablation.py \
  --baseline /path/to/checkout-at-c446ab3ea08c65454204a29f3a703b6f32eca424 \
  --output /tmp/machine-copy-ablation.json --cpu 5 --cpu 8 --rounds 8
python3 -m unittest discover -s tests -p 'test_machine*py' -v
```

The flag remains opt-in, Linux x86-64 typed native O3 only. Existing unsupported target/backend, FFI, GPU and parallel callback gates remain unchanged. Default binaries reproduced the pinned parent for every measured source.

## Formal exact-output paired timing

20 measured randomized pairs/core after 2 warmups. Room: whole six-frame checksum-only process with the same prebuilt visibility map, divided by six. Exact **768,000 RGB pixels** independently compared across 12 camera/light cases, against the original C oracle, old opt-in and default. GCC uses the same fused source/algorithm and compact map for timings.

| CPU | Default Star Thought | Prior opt-in | New opt-in | GCC C17 |
|---|---:|---:|---:|---:|
| 5 | 16.683 ms/frame | 17.854 | 16.786 | 14.757 |
| 8 | 15.926 ms/frame | 17.007 | 15.996 | 14.016 |

The new opt-in is **5.9–6.0% lower elapsed time vs the earlier opt-in** (37/40 paired wins), but still 0.4–0.6% longer than the default median here (14/40 paired wins against default). The goal of beating optimized C has not been achieved. The old layout-preserving ablation did not resolve the old slowdown, while direct producer coalescing and avoiding unnecessary scalar merges recovered most of it. This is evidence for the redesign, not proof of a unique microarchitectural cause.

Independent strict binary64 neural training (batch 256, four full SGD epochs): **19,604 binary64 outputs**, all updated weights, gradients, losses and predictions verified against the independent oracle every timed run. Whole process including file I/O.

| CPU | Default | Prior opt-in | New opt-in | GCC C++17 | Tuned C++ tile-8 |
|---|---:|---:|---:|---:|---:|
| 5 | 6.443 ms | 6.637 | 6.784 | 8.167 | 6.394 |
| 8 | 6.368 ms | 6.499 | 6.406 | 7.701 | 5.749 |

Cost model rejects two opportunities, keeps one web. No robust training speedup.

Independent existing vector dynamics (60,000 steps): 2 producer retargets and 4 static memory operations removed. All 6 final values exact on every timed run. Separately printed **360,006 diagnostic values** (all states and sums at every step, plus final results) are text-identical to the matched optimized C++ reference and to both compiler ablations. Whole process timing:

| CPU | Default | Prior opt-in | New opt-in | GCC C++17 |
|---|---:|---:|---:|---:|
| 5 | 1.243 ms | 1.278 | 1.300 | 1.274 |
| 8 | 1.106 ms | 1.206 | 1.101 | 1.112 |

Mixed, not a general win. Source/packed identity for the room and vector compiler paths was verified, as were the three final timed opt-in binary hashes after the final conservative overlap gate.

Focused tests execute real machine in-place two-address updates, all reaching predecessors of a join, refuse side-exit and destination-operand conflicts, preserve upper lanes and RIP relocations, and compare exact rounding/sticky flags in all four rounding modes on actually coalesced arithmetic. Earlier tests cover allocated loop backedges, exact raw NaN/subnormal/signed-zero words, canonical escape, packed parity, FFI/backend/parallel/worker gates, checked buffer aliases and wrapping offsets, MXCSR/DAZ/FTZ, unmasked SIGFPE and precise trap order.

Keep the default compiler unchanged. The next major stage is a unified machine virtual-register backend with physical register classes, splitting across general edges, interleaving original physical live ranges and stack webs, and profile-guided allocation rather than post-emission restrictions.
