# Triangle BVH acceleration for portable Vulkan ray tracing

The reusable [native BVH package](bvh.md) builds a deterministic,
median-split triangle hierarchy and exports its bounds, escape links,
leaf ranges, triangle data and original IDs. The
[portable compute image kernel](gpu-image-kernels.md) can now follow
data-dependent indices behind proved runtime guards. This lets a Cicada
shader traverse the same exported hierarchy instead of testing every
triangle for every ray.

## Render

On a Linux x86-64 Vulkan host with the same build prerequisites as
[the compute ray tracer](gpu-raytrace.md):

```sh
python3 examples/gpu-bvh/render.py /tmp/cicada-bvh.ppm
```

The default hardware-class adapter policy does not silently select
software. For a deliberate software run, add `--allow-software`.
Use `--brute` to render the exact same scene with no BVH traversal,
`--precision f64` for the optional binary64 shader profile, and
`--width`, `--height`, `--repeat` or `--device` as appropriate.
A new PPM file is written; existing files are not overwritten.

## Reusable pieces

1. [Cicada scene preparation](../packages/apps/gpu-bvh.cicada)
   creates an indexed scene containing six boxes and a floor. It passes
   positions, indices and linear RGB material data through the native
   `bvh.build` package and validates the result with `bvh.valid`.
2. The [wrapper](../examples/gpu-bvh/render.py) packs the exported scalar
   data to little-endian binary32 and appends a mode flag. It does not
   build or traverse the BVH in Python.
3. The [Cicada compute shader](../examples/gpu-bvh/scene.cicada)
   tests ray/AABB slabs, jumps through preorder escape links, and only
   executes Moller–Trumbore intersections for triangles in intersected
   leaves. It finds the nearest hit, computes a triangle normal,
   directional Lambert lighting, atmospheric attenuation and a background.
4. The existing generic Vulkan image host dispatches the shader and reads
   back RGBA8. Both BVH and brute-force modes use the **same compiled
   shader**, scene data and shading code. Diagnostic modes encode exact
   per-pixel triangle-test and BVH-node counts in the red/green channels.

The native package supports up to 32,768 triangles, while this first
portable GPU example uses an intentionally small and proved traversal
budget: at most 64 nodes, 128 triangles, four triangles per leaf, and
64 loop iterations. Data-dependent node metadata is converted to
integers only under finite-range guards, and every dynamic array access
has an explicit bounds proof. The shader checks forward escape links and
fails closed (magenta) for invalid traversal metadata rather than reading
outside the input. Native `valid(scene)` remains the precondition for
the exported BVH data. The shader does not validate all arbitrary tree
topology at runtime.

## Verified work reduction

On **Mesa llvmpipe LLVM 19.1.7, device type CPU** the default scene
contained 51 BVH nodes and 74 indexed triangles. At 480×320:

| Mode | Triangle intersection tests | AABB tests |
| --- | ---: | ---: |
| Brute-force | 11,366,400 | 0 |
| BVH | 1,361,153 | 3,077,250 |

The BVH performs **88.02% fewer triangle tests** (8.35× fewer), with
identical RGBA bytes for all 153,600 pixels. The f32 and f64 profiles
also matched the same image on this test adapter. Reproduce the measured
work and image hash with:

```sh
python3 benchmarks/gpu-bvh/verify.py --allow-software
```

The [receipt](../benchmarks/gpu-bvh/verification.json) records actual
software Vulkan execution and the output hash. [Independent scene tests](../tests/test_gpu_bvh_scene.py)
compare brute rays, accelerated rays and an independent Python
plane/barycentric triangle oracle; a malformed root escape link produces
the diagnostic color instead of out-of-range memory access.

The native BVH package separately tested 4,096 separated triangles with
256 rays. It performed 1,024 primitive tests versus 1,048,576 brute-force
tests, with 5,376 node tests. That deliberately separated scene illustrates
scaling, not a universal 1,024× rendering speed claim.

Intersection counts are **not FPS**. Traversal still incurs box tests,
memory loads and branching, and software-adapter wall time is not a
physical-GPU measurement. The demo currently traces primary triangles
with diffuse lighting, not triangle shadow/reflection traversal, path
tracing, dedicated RTX/RDNA acceleration or a production scene engine.
Larger GPU hierarchies, hardware ray queries and asynchronous rendering
remain next steps.
