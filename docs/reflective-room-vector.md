# First-class vector values in the reflective room

The [vector room](../benchmarks/reflective-room/room-vector.cicada) uses
the new local value-vector syntax for the same [reflective-room
workload](reflective-room.md): two metallic spheres, six room planes,
four sampled lights, four reflection bounces, and the same tone mapping.
The math is still authored Cicada. The helper now accepts three
`v3` values and a radius, with ordinary scalar return:

```text
@1:hit(o:v3,dir:v3,c:v3,radius:d)d{
 a:=o-c;b:=dot(a,dir);h:=b*b-(dot(a,a)-radius*radius);
 ?h<0.0{^1000000.0;}q:=s(h);t:=-b-q;?t>0.001{^t;}
 t=-b+q;?t>0.001{^t;}^1000000.0;
}
```

For lighting and reflection the source can express vector operations
directly:

```text
acc=acc+weight*(base*diffuse+v3(sp));
weight=weight*(refl*(v3(0.7)+0.3*base));
nd:=2.0*dot(n,dir);dir=dir-nd*n;
```

The compiler's named-source vector values lower to scalar local lanes,
not heap-owned records or arrays. No vector math library, runtime
allocation per operation, or renderer-specific intrinsic is involved.
This milestone adds a general readable, allocation-free vector
**source value** abstraction with scalar-return function parameters.
It does not yet provide automatic vector-lane SIMD packing or an
independent vector return ABI. The original scalar shader and its
existing benchmark remain unchanged.

## Exact pixels and source tokens

The [verification script](../benchmarks/reflective-room/verify_vector.py)
compiles O3 scalar and vector Cicada sources using the same candidate
compiler, with identical data, resolution and output. The C++ reference
uses the same ordinary binary64 algorithm with
`-O3 -fno-fast-math -ffp-contract=off`. Before accepting a timing result
it checks the complete 320×200 RGB streams for **all 64,000 pixels**.
Result SHA-256:

```text
0d8ee8959a90218447b444f4054398211a5adadd7a62944106f1992ec6a31d87
```

Every timed checksum matched: 814910394356.

| Complete authored program | o200k_base | cl100k_base |
|---|---:|---:|
| Original scalar Cicada | 2,447 | 2,438 |
| Scalar Cicada, hoisted fixed scene fields | 2,479 | 2,470 |
| Vector Cicada with splats | **1,920** | **1,909** |
| Matched C++ | 1,774 | 1,761 |

The vector source cuts 21.5–21.7% of the original Cicada checksum program
tokens. C++ remains shorter on this workload. The counts include the
same complete Cicada checksum driver and C++ complete program (with
its additional optional pixel-output path), not paid-model input,
generation reliability or actual AI billing.

## Matched timing, with a hoisting control

The vector source naturally reuses immutable sphere centers/radii from
the scene array. To avoid attributing fewer checked scene loads entirely
to vector syntax, the script also measures a scalar source with precisely
those same scene fields hoisted. All four sources produce identical
pixels. The original scalar program built using the unchanged parent
compiler (public commit `233d69ca72e00b10f6b6eef5e45fb142dd7f597c`) was
byte-identical to the scalar candidate executable.

Single logical CPU, 24 interleaved measured rounds each, after three
warm-up rounds per candidate. Process startup plus rendering/checksum;
compilation and image writing excluded. GCC 14.2.0 C++.

| Logical CPU | Original scalar (ms) | Scalar hoisted (ms) | Vector (ms) | C++ (ms) |
|---|---:|---:|---:|---:|
| 5 | 29.519 | 26.691 | 26.926 | 21.589 |
| 8 | 29.686 | 27.073 | 26.786 | 21.595 |

The vector rewrite is roughly 9–10% faster than the original scalar
workload, but **essentially neutral compared with the equally hoisted
scalar control**. The measured runtime reduction comes from reuse of
scene data, not proof of a new native SIMD speedup. C++'s elapsed time
is still approximately 20% lower (around 1.24–1.25× higher throughput
on this exact run). Star Thought's next general compiler opportunities
are retaining independent lanes in packed registers, reducing scalar
snapshot copies and spills, and preserving existing operation/evaluation
order while lowering to SIMD. No workload-specific opcode is warranted.

The [receipt](../benchmarks/reflective-room/vector-verification.json)
records every sample, hashes of the measured compiler files/vector source
and executable, compiler version, token counts, and exact image checksum.
Reproduce from the repository root:

```sh
python3 benchmarks/reflective-room/verify_vector.py --verify-only
# Optional tiktoken dependency for source token comparison.
# Choose CPUs available on an otherwise idle machine.
python3 benchmarks/reflective-room/verify_vector.py --runs 24 --cpu 5 --cpu 8 --tokens
# Add --baseline ../pinned-parent to compare the unchanged scalar executable.
python3 -m unittest discover -s tests -p test_vector_values_independent.py -v
```

Independent tests cover v2/v3/v4 arithmetic through native O0/O1/O2/O3/Os
and the C reference backend; packed/source executable identity; no
array/record allocation in scalar local vector math; random dot/cross/
normalization; ordered cancellation, signed zero, NaN and infinity;
single-evaluation scalar splats and effectful lane constructors;
assignment snapshots, component stores, short circuit and loops;
flattened 10-scalar-argument helper ABI and value-copy semantics;
wrong vector widths/uses and prior user aliases; and every room pixel.

These results are native CPU measurements, **not hardware GPU FPS**.
The renderer can also compile through the bounded compute-image shader
path where the scalar-lowered source fits that profile. Both explicit precision
profiles were tested through actual Vulkan compute dispatch; the f32
1600×1000 vector room was byte-identical to the scalar output on llvmpipe
(all 1.6 million RGB pixels). A physical GPU
benchmark and further backend-wide optimization are separate work.
