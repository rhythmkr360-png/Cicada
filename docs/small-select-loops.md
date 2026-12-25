# Index-dependent choices in small native loops

Star Thought can resolve repeated integer decisions in a small, fixed loop
before execution. In the reflective room, those decisions choose one of four
light positions. In a separate 3×3 Sobel filter they choose the horizontal
and vertical edge weights for each neighboring pixel. There is no lighting
or image-processing primitive in this pass.

For example, these two conditions depend only on the known tap number:

```text
for tap in 9{
 dx:=tap%3-1;dy:=tap/3-1;
 wx:=dx;?dy==0{wx=2*dx;}
 wy:=dy;?dx==0{wy=2*dy;}
 val:=x2(data,(y+dy)*width+x+dx);
 gx+=wx*val;gy+=wy*val;
}
```

At native Linux x86-64 `-O3`, the compiler can emit one body for each
iteration, in the original order, with the unused sides of these decisions
removed. It does **not** compute `val` at compile time: the access, its bounds
check, any failure, and its position relative to other effects remain.

## Proof and limits

- Check the immediate preceding integer assignment, literal upper bound,
  strict `<` comparison, 2–9 trips, and exactly one unconditional `+1`
  update. Scan nested blocks and inline bodies for any other index write.
  Decline dynamic bounds, nested loops, larger bodies or nonunit strides.
  Actual induction writes, including the final live-out value, remain.
- Use typed integer/boolean facts for this iteration and its local aliases.
  Arithmetic wraps exactly as the source does. Never fold a potentially
  trapping quotient/remainder; retain only known, effect-free predicates or
  a known short-circuit result. Calls, checked loads, numeric casts and
  floating-point operations are not interpreted. Unknown conditions keep
  both arms; only facts shared by both arms can survive their join.
- Require at least two distinct conditions to **vary** over the known
  iterations. This isn't blanket loop unrolling. No speculative floating
  arithmetic, branch profiling, out-of-order execution or fast-math.
- Bound each body to 512 IR nodes and depth 48, with at most 2,200 trial
  nodes per loop, 4,096 extra nodes and 32,768 trial node visits per module.
  Each iteration has independent internal nodes for later range analysis.
  Windows, freestanding, raw parallel kernels and lower optimization levels
  stay on their existing paths. The ablation switch is
  `--no-small-select-loops`; inspect `specialized_small_loops` and
  `specialized_index_conditions` with `cicada.py opt-report`.

## Matched CPU runs

Identical Cicada source before and after, 40 randomized interleaved rounds
per logical CPU after four warm-ups, including process startup. Sobel also
includes loading input and allocating the output buffer; neither timed
program serializes its full image. C++ was compiled with baseline x86-64
`-O3`, no fast-math and no fused multiply-add.

| Workload | CPU | Previous Cicada | Specialized Cicada | C++ |
|---|---:|---:|---:|---:|
| Reflective room, 320×200 | 5 | 25.169 ms | 23.979 ms | 22.412 ms |
| Reflective room, 320×200 | 8 | 25.145 ms | 24.750 ms | 22.216 ms |
| Sobel edge filter, 640×360 input | 5 | 6.705 ms | 5.105 ms | 3.496 ms |
| Sobel edge filter, 640×360 input | 8 | 6.621 ms | 5.060 ms | 3.449 ms |

Room median elapsed time fell 1.6–4.7%; for the edge filter it fell
23.6–23.9%. C++ still finished first in both workloads. These are native CPU
measurements, not GPU frame rates. The tradeoff is code size: the executable
ELF segment grew by 3,392 bytes (room) and 758 bytes (filter).

All 64,000 room pixels match the C++ reference byte for byte. All 228,404
interior Sobel magnitudes taken from the repository's existing render match
the C++ implementation and an independent Python convolution. The native
ablation exactly reproduces the pinned parent's executable for both. Native
O0 and generated C match the checksums, and compiling packed source produces
identical optimized native binaries.

## Reproduce

```sh
python3 -m pip install -r requirements-dev.txt
python3 -m unittest discover -s tests -p test_small_select_loops.py -v
python3 benchmarks/small-select-loops/verify.py --output check.json
# Optional: add a checkout of 7f449844d854e0dd4ef4909551db5ab3c7e0db65
# and choose currently available CPUs to rerun paired timings.
python3 benchmarks/small-select-loops/verify.py --baseline ../parent \
  --cpu 5 --cpu 8 --runs 40 --output timings.json
```

[Full timing samples, input/output and executable hashes](../benchmarks/small-select-loops/verification.json).
