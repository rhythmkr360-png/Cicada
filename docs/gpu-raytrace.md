# Portable compute-shader ray tracing in Cicada

This example uses the [general Vulkan image-kernel ABI](gpu-image-kernels.md) to trace actual rays
through a small scene. It does not use the triangle rasterizer, an
external rendering engine, or hardware ray-tracing extensions. The
ray/sphere intersections, primary rays, secondary shadow rays, a reflected
floor ray, Blinn highlights and atmospheric attenuation are
[ordinary Cicada shader source](../examples/gpu-raytrace/scene.cicada).

## Run

Use a Linux x86-64 host with Python 3.12+, a C11 compiler, Vulkan
headers and loader, compatible Vulkan compute driver, and the offline
`glslangValidator` and `spirv-val` utilities.

```sh
python3 examples/gpu-raytrace/render.py /tmp/cicada-rays.ppm
```

The default explicitly compiles the f32 compute profile and selects
a hardware-class Vulkan adapter. For a deliberate software test:

```sh
python3 examples/gpu-raytrace/render.py /tmp/cicada-rays-software.ppm --allow-software
```

Use `--width` and `--height` to change the frame dimensions (default
640×360), `--repeat N` to reuse the uploaded scene and image pipeline,
`--device N` to select an adapter, and `--precision f64` to request
binary64 math on a device with shaderFloat64. The portable f32 profile
does not require shaderInt64, shaderFloat64, or a ray-tracing extension.

A scene is one or more records, each seven little-endian binary32 values:
center x/y/z, radius, and linear red/green/blue. `--scene FILE` accepts
a different file of complete 28-byte records. Positive finite radii and finite
positions and RGB in [0,1] are required. The default scene has three spheres
and a floor; the same source was compiled and rendered with five spheres.
The scene count is a compile-time contract for each runner, subject to
checked loop and work-budget limits. Scene values can change without
recompiling that runner. There is no special ray-tracing opcode.

The [counted-loop implementation](../examples/gpu-raytrace/scene.cicada)
uses 1,486 raw o200k source tokens versus 1,959 in its explicit three-sphere
[reference](../benchmarks/gpu-raytrace/explicit.cicada), a 24% reduction.
The compiled f32 shader is 38,920 versus 47,024 bytes; all 230,400 pixels
are identical. These are source and binary size measurements, not measured
AI reasoning, cost or physical-GPU throughput. Reproduce with
`python3 benchmarks/gpu-raytrace/verify.py --allow-software --tokens`.

The [wrapper](../examples/gpu-raytrace/render.py) compiles the pixel
function into validated SPIR-V, builds the [generic C Vulkan image host](vulkan-image.md),
packs the camera-scene input data and converts the output RGBA bytes to
a new PPM image. It does not trace rays or compute lighting. The compiled
native renderer can be run independently of Python and the offline tools.

## Actual verification

On the Mesa llvmpipe test adapter (LLVM 19.1.7, Vulkan reports
`deviceType=CPU`), the 640×360 f32 and f64 outputs shared **230,376 of
230,400 exact RGB pixels**; the remaining 24 pixels differed by no more
than one channel code value. This precision comparison is for this
scene and software adapter, not a universal cross-device bit-equality
guarantee.

The f32 PPM SHA-256 was
`b904e27033dd733872c4bd5b3ccf8172b06c5f1e8f7ca07797982df929416d84`.
Both profiles produced the correct image in a single flattened multi-workgroup
dispatch on this adapter, with guards for partial final groups. The
generic host additionally verifies split dispatches for much larger images.

The [independent test](../tests/test_gpu_raytrace_scene.py) evaluates
actual ray/geometry intersections and shading through separate Python
vector math. Two scene inputs at 97×61 (non-multiple of the 64-thread
workgroup) were independently dispatched under both f32 and f64. All
23,668 RGB pixel results matched the oracle exactly on the test adapter,
including a changed sphere material. An additional five-sphere input
matched 5,917 more pixels exactly on the f32 profile. A separate native CPU build checks
the same mathematical scene. The host also built and produced the same
f32 image with GCC 13.3 (warnings treated as errors).

```sh
python3 -m unittest discover -s tests -p test_gpu_raytrace_scene.py -v
```

This is compute ray tracing with real shadow/reflection geometry, not
dedicated RTX/RDNA ray-tracing acceleration, path tracing, full global
illumination or a complete renderer. The [triangle BVH path](gpu-bvh.md) adds reusable native hierarchy construction
and checked GPU triangle traversal. Larger arbitrary mesh geometry, multisample accumulation,
temporal reuse and physical GPU benchmarks remain future work. Timings
from llvmpipe are CPU software measurements, not GPU FPS.
