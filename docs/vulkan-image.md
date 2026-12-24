# Portable compute-image Vulkan resources

The new [compute-image host API](../gpu/image_vulkan.h) is a separate
opt-in path from the [CPU backend](native-backend.md), the [x23 integer
compute runner](vulkan-kernels.md), and the [indexed graphics
pipeline](vulkan-mesh.md). It submits a validated, authored Cicada
pixel function through a **Vulkan compute pipeline**. Each invocation
calculates one pixel using dimensions, coordinates and an immutable
scene buffer. Applications can implement ray tracing, image generation,
procedural effects or other independent pixel computations in this
general interface. The C host itself has no ray/scene-specific algorithm.

This is portable compute, not the Vulkan hardware ray-tracing pipeline
extensions, acceleration structures or RT-core use. A physical GPU is
required to establish actual hardware performance. Verified submission
and exact output here used **Mesa llvmpipe**, a CPU software adapter
(LLVM 19.1.7), not a hardware GPU.

## Build and run

On little-endian Linux, use a Vulkan 1.1+ driver/loader, Vulkan headers,
a C11 compiler, Python 3, glslangValidator and spirv-val. The command
invokes Star Thought's `gpu-image` compiler, validates its resulting
SPIR-V, checks the exact compute-image resource interface, and embeds
the shader and its scene count in a native executable. Python and shader
compilation tools are not needed to run the resulting executable.

```sh
python3 gpu/build_image_runner.py scene.cicada pixel --precision f32 --scene-count 21 -o image-renderer
./image-renderer --list
./image-renderer scene.f32 output.rgba 640 480
# Deliberate CPU/software or virtual-adapter test:
./image-renderer --allow-software --repeat 5 scene.f32 software.rgba 640 480
```

The command assumes a `pixel` entry with exactly 21 scene values; select
the entry / count required by your actual source. `f32` uses portable
binary32 shader arithmetic; the opt-in `f64` arithmetic profile requires
the `shaderFloat64` device feature. The stored input stays binary32 in
both profiles, and output always RGBA8. Compilation detects required
64-bit features and the native runner enables only the needed flags.
Ordinary CPU Cicada floating-point semantics are not silently changed.
For one confirmed ray-tracing program and CPU-reference comparison, see
the separate [GPU ray-tracing example](../examples/gpu-raytrace/).

The scene file is **exactly** N consecutive little-endian IEEE binary32
values, with no header, trailing data or nonfinite values. N is fixed
at shader build time (0–1,048,576, or up to 4 MiB); a zero-length scene
file is valid for a shader that never reads scene cells. The output is a
new raw RGBA8 file of `4*width*height` bytes in top-to-bottom row-major
pixel order. No external image decoder/saver is required. For example,
the four channels of a pixel can be interpreted as Python
`tuple(data[4*i:4*i+4])`. Each dimension must be 1–16,384 and total
pixels ≤16,777,216 (up to a 64 MiB frame). The output path must not
exist; source files are never overwritten. Malformed file sizes,
nonfinite values, invalid dimensions, unavailable adapters or Vulkan
failures exit nonzero.

Hardware-class selection (driver-reported integrated or discrete GPU)
is the default; the host refuses to silently fall back to a software
adapter. `--allow-software` explicitly permits CPU/virtual adapters.
`--device N` selects an exact enumerated index. The `--list` JSON shows
the adapter name/type, vendor/device IDs, hardware classification,
shaderInt64/Float64 support, and eligibility at the minimum output
capacity. The actual run checks the requested buffer capacities too.
A supported compute queue, host-visible compatible memory, two storage
buffer descriptors, workgroup size 64, sixteen push-constant bytes,
and required shader features are necessary. Specific buffer allocations
may still fail even on an otherwise eligible adapter.

`--repeat N` submits 1–1,000 complete frames on one uploaded scene, using
one pipeline, descriptor set, pair of mapped buffers, command buffer
and fence. JSON reports adapter info, required feature flags, scene
count, dimensions, frame count, dispatch commands/frame and separate
wall-time setup, upload, dispatch-record-submit-wait, host readback and
file write phases. These wall times (potentially warm driver cache),
especially llvmpipe ones, are **not physical GPU timestamps, PCIe
bandwidth or display FPS**.

## Fixed shader and dispatch ABI

* Compute entry `main`, local size **64×1×1**. Set 0 binding 0 is a
  readonly std430 block containing a runtime array of binary32 scene
  values, stride four bytes. Set 0 binding 1 is a writeonly std430
  block containing a runtime array of packed uint32 RGBA output values,
  stride four bytes.
* One push constant block of four uint32 fields at byte offsets 0,4,8,12:
  width, height, scene_count and flat base pixel. No other resources,
  buffers, push constants or descriptors are admitted by the runner
  builder.
* The generated shader checks scene_count matches the compiled count,
  checks dimensions and total, and guards invocation against
  `total-base` before adding base. It computes x = index % width,
  y = index / width. The packed output uses low-to-high bits R,G,B,A
  (little-endian bytes in that order); source math is responsible for
  producing its normalized color before the documented shader quantization.
* The host checks the complete scene memory length before upload and the
  complete frame capacity before submission. For count zero, it binds
  one zero-initialized four-byte sentinel allocation; the generated
  zero-scene shader cannot read user values. The compiler is responsible
  for proving permitted scene indexing and bounded shader execution.
* Dispatches use a portable cap of 65,535 workgroups per command in
  addition to the device limit. Larger images are split into contiguous
  flat base ranges. Compute-to-compute ordering between chunks covers
  storage-buffer writes; the shader guard protects the final partial
  group. Host-to-compute and compute-to-host barriers cover mapped
  transfers. After the final fence wait, noncoherent memory is explicitly
  invalidated before CPU copy. Noncoherent scene memory is flushed
  after upload. No GPU-visible pointers or shared input/output memory.

The builder invokes the actual compiler on the selected source entry
and scene count; the count is not guessed from arbitrary binary
SPIR-V. It checks the shader entry/stage, local size, storage classes,
block member offsets, runtime-array element types/strides,
readonly/writeonly decorations, fixed descriptor set/bindings and
optional capabilities, then passes the **same bytes** through
`spirv-val --target-env vulkan1.1` before embedding. No arbitrary
runtime SPIR-V load occurs. SPIR-V validation/reflection is not a
security sandbox or proof of output completeness. The reusable C API
accepts only trusted reviewed shader code implementing this exact
interface and declared scene count; as with any native GPU driver,
do not run untrusted shaders.

## Reuse resources in another host application

The [C11 library](../gpu/image_vulkan.c) exposes a synchronous owning
context independent of the CLI. Compile/link with `-lvulkan`.
This is a C resource API, not a new Cicada pointer/ownership ABI.

```c
CicImageConfig cfg = {
    .pixel_capacity = 640*480,
    .scene_count = 21,
    .device_index = -1,
    .allow_software = 0
};
char error[CICIMAGE_ERROR_SIZE];
CicImage *m = cicimage_create(&cfg, shader_words, shader_bytes, error);
if (m) {
    uint32_t commands;
    if (!cicimage_upload(m, scene_floats, 21) &&
        !cicimage_dispatch(m, 640, 480, &commands) &&
        !cicimage_read(m, rgba, 640*480*4)) {
        /* use exact RGBA8 pixels */
    }
    cicimage_destroy(m);
}
```

Supply the required shader feature flags in cfg, where applicable.
`cicimage_list` checks the same config limits as creation. Contexts
are single-thread/single-caller unless externally synchronized. The
caller owns all source/output arrays and no caller pointer is retained.

Creation allocates persistent mapped scene/output buffers, shader module,
descriptor layout/pool/set, pipeline layout/pipeline, command pool/buffer
and fence once. Both buffers are zero-initialized and require host-visible
memory. This is a correctness-first mapped-buffer design; no dedicated
device-local staging or asynchronous frame overlap is implemented. No
per-frame allocation or object recreation is done. 
`cicimage_upload` validates full count and all values before copying;
a replacement scene with the same count can be uploaded and reused.
Frames may vary width/height within the original pixel capacity.
Increasing capacity or changing shader/scene count requires a new context.
A read returns the last successful dispatch, even after another scene
upload. Invalid upload, dimensions, or read length leaves previous
valid state unchanged. A Vulkan API failure poisons the context;
destroy it. Creation failures and normal destruction release resources
in dependency order and wait idle before teardown.

## Independent verification

```sh
NIRAL_TEST_VULKAN_VALIDATION=1 python3 -m unittest discover -s tests -p test_vulkan_image.py -v
```

Four focused tests passed on llvmpipe with Khronos validation
and synchronization validation requested. They independently compile
a simple GLSL shader exercising exactly the low-level host ABI and
verify every pixel: partial workgroups, multiple frame sizes, scene
replacement and zero count, independent contexts, rejected malformed
late scene data and dimension changes preserving previous frame,
hardware-only refusal, exact file length/no overwrite, and wrong
shader interface before output. One image spans **4,195,328 pixels**,
crossing the 65,535-workgroup cap; two repeated submissions produce
the same complete oracle-matched frame. No validation errors/warnings
were reported. The host tests do not assume that the GLSL diagnostic
is the Cicada compiler. A separate run of the actual compiled Cicada
gradient (three scene values, bounded scene sum) also matched every
RGBA component of a 65×33 image against an independent binary32
rounding oracle, 2,145 pixels total. The integrated ray-scene test
exercises a more substantial Star Thought-produced shader. Vulkan-dependent tests
skip only when optional tools or eligible adapter are unavailable.

Missing: physical GPU performance/compatibility measurements, device-
local buffers and timestamp queries, GPU acceleration structures/BVH
extensions, hardware RT cores, asynchronous submissions, arbitrary
scene schemas/pointers, cross-pixel shared writes, image sampling,
a renderer/engine and mobile/WebGPU target.
