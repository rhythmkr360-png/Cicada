# Experimental: keep short vector calculations together

`--vector-chains` is an opt-in **compiler** option, not a new language feature.
It compiles ordinary independent binary64 calculations into SSE2 operations on
two values at a time. It can keep suitable loop-carried pairs in registers
even when the scalar gain changes with the loop index. No CPU extension beyond
the x86-64 SSE2 baseline is required.

For example, four channels can follow four targets with a changing gain:

```text
for i in n{
 g:=0.00071+0.00012*d(i%11);
 p=(p+(target-p)*g)*0.99998+v4(0.000013,-0.000005,0.000007,-0.000002);
}
```

Two registers hold the four live channels between ticks. There is no
per-iteration repacking or mask check on this path. Compare this to
[local-lane SIMD](local-lane-simd.md), which requires an entire loop of
matched paired assignments and a counter update. The new scanner also
recognizes straight-line segments inside branches, including odd-width
three-component calculations with an exactly evaluated scalar third lane.

## Evidence

Randomized paired single-core runs on an Intel Xeon Platinum 8573C with
GCC 14.2.0. Each median below includes whole-process startup, with 24
recorded processes and three discarded warmups per mode per CPU. The
room numbers are per frame within six-frame processes. These are not
measurements on a physical GPU or a general language ranking.

| Program | CPU | Cicada default, ms | With flag, ms | C/C++ reference, ms |
|---|---:|---:|---:|---:|
| Four-channel filter, 900,000 ticks | 5 | 6.43 | **5.11** | 6.05 |
| Same filter | 8 | 7.10 | **5.41** | 6.41 |
| 2D particle pass | 5 | 12.66 | **12.01** | 12.64 |
| Same particles | 8 | 13.90 | **13.14** | 12.91 |
| Reflective room, 320×200 | 5 | 16.17 | 16.04 | **14.41** |
| Same room | 8 | 17.33 | 17.44 | **15.29** |
| Cross-product motion, 60k steps | 5 | 1.29 | 2.19 | 1.33 |
| Same motion | 8 | 1.33 | 1.47 | 1.22 |

The filter won 23/24 pairs on each CPU; median paired speedups were
1.25×/1.26×. The particle pass obtained about a 1.06× paired speedup on
both cores, winning 16/24 and 15/24 pairs. The room was essentially flat;
matched C still rendered faster. The cross-product case **regressed** and
was noisy: ratios within each randomized pair imply slowdowns of roughly
4%/12%, which is not the same statistic as the quotient of the separate
medians above. The unchanged heat-diffusion binary provided a timing-noise
control. In the matched C room's `main`, GCC produced no packed double
arithmetic even with `-O3`: multiple independent lanes exist, but gathering
and extracting them is not always worth the cost. The option stays **off by
default**.

A separate [path-count diagnostic](../benchmarks/vector-chains/room-paths.json)
helps explain the room result. On six 320×200 views with the original lights,
four of the six compiled straight-line regions are copies of a numerical
fallback. Its condition was tested 3,842,278 times and taken **zero** times.
The same frames executed 2,627,554 primary sphere tests. Counts are not
CPU times, but they distinguish a good profiling candidate from an untaken
branch. [Reproduce these counters](../benchmarks/vector-chains/room_paths.py)
without instrumenting the timed programs.

Independent results:

- Full room RGB: 6 cameras × 2 light positions × 2 resolutions (320×200,
  640×400). All 3,840,000 pixels matched the uncached C oracle, byte for
  byte, in the default and opt-in builds.
- The four-channel filter matched the scalar C++ specification at every
  tick of a diagnostic 2,048-step run, plus all four final values in
  that run and the separate timed 900,000-step run.
- The motion diagnostic matched C++ on 360,006 values. Particle and
  diffusion buffers matched the independent references on 524,288 and
  228,404 binary64 values respectively. All five named/packed input
  pairs produced identical opt-in executable bytes. For each workload,
  the default executable also matched the pinned parent byte for byte.

## Selection and guarantees

- The planner consumes checked, slot-colored scalar IR, not source names,
  types such as `v3`, or benchmark identifiers. Control-flow liveness
  accounts for inline returns and loop back-edges. SSA versions retain
  the order of assignments even when coloring reuses a physical slot.
- A candidate has at most 32 statements, 64 arithmetic nodes and two to
  four final live outputs. It must be a forest of matching ordered
  `+`, `-`, `*`, `/`, `sqrt` or sign-negation trees with at least three
  operations per lane. Every original arithmetic node must occur **once**
  in that forest: no dropped flag-setting calculation and no recomputed
  shared result. A pair of independent ordered dots may be evaluated
  together, but terms of a single dot are never regrouped. There is no
  FMA, approximate reciprocal or fast-math mode. Scalar power-of-two
  division treatment is preserved per lane.
- Computations may use literals and scalar locals only. Calls, checks,
  pointers, buffer reads/writes, and branches are boundaries. Every input
  is read before committing the final writes. A packed load from the
  frame is used only for two proven adjacent source words. Plans exceeding
  available scratch registers are rejected. Functions exceeding the
  existing slot-coloring budget or the 20,000-node limit are not annotated.
- A passive MXCSR snapshot checks the six exception masks in a normal
  SysV function; it does not alter them. All masks must be set to use
  packed arithmetic. The original scalar implementation runs if any
  exception is unmasked, preserving the *first* synchronous exception.
  Rounding mode, DAZ/FTZ, NaN operands and signed zero are left intact.
  In masked execution, the operations and resulting sticky exception
  flags are the original ones. A zero-trip loop does no speculative
  floating arithmetic.
- A resident-pair loop also proves a stable exclusive upper bound,
  unconditional unit induction increment, closed lane identities, no
  conflicting reads/writes in the surrounding scalar steps, and enough
  scratch registers. It spills results back to their exact scalar slots
  on exit. Unsupported loops can still contain an independently safe
  straight-line chain; there is no arbitrary control-flow vectorization.
- Hosted native Linux x86-64 at `-O3` only. Foreign-ABI programs, parallel
  map kernels and admitted threaded callbacks retain their previous
  emitters. Combining this option with either experimental machine-value
  or machine-spill pass retains the machine-only executable: a packed frame
  read must not be rewritten using a single-word alias model. Windows,
  freestanding and lower optimization levels do not use
  this pass. The C backend rejects the option. The source and packed
  wire format are unchanged.

## Reproduce

```sh
python3 cicada.py opt-report benchmarks/vector-chains/response.cicada -O3 --vector-chains
python3 cicada.py run benchmarks/vector-chains/response.cicada -O3 --vector-chains
python3 -m unittest discover -s tests -p test_vector_chains.py -v
# Supply a clean checkout at e4634561214a9e8230d21d340889ef8e64799259.
# Select two CPUs allowed by your process affinity, not necessarily 5 and 8.
python3 benchmarks/vector-chains/verify.py --baseline /path/to/parent \
  --cpu 5 --cpu 8 --rounds 24 --output /tmp/vector-chains.json
```

[Exact outputs, binary hashes, per-pair raw timings and compiler flags](../benchmarks/vector-chains/verification.json).
