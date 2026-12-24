# Textured, lit, multi-object Vulkan scene

The [material shader profile](material-shaders.md) and [Vulkan material resources](vulkan-material.md) extend Cicada's flat Vulkan graphics foundation with
UV coordinates, camera-space normals and explicit base-level texture
sampling. It keeps the old flat shader and mesh formats available.

## Render

On a supported Linux host with the same prerequisites as the
[Vulkan mesh scene](vulkan-mesh-scene.md):

```sh
python3 examples/vulkan-material/render.py /tmp/cicada-material.ppm
```

Use `--allow-software` only for a deliberate software/virtual-adapter test,
`--precision f64` if the adapter supports binary64 shader arithmetic,
`--device N` to choose an adapter, and `--repeat N` to repeatedly draw
with the same resources. The default selects the portable **f32 material**
profile and requires a hardware-class Vulkan graphics adapter.

## Pipeline

- [Native Cicada scene preparation](../packages/apps/vulkan-material.cicada)
  creates two independent boxes and a thin floor slab. It applies model
  and camera matrices, calculates face normals, defines local UVs, and
  emits face-colored indexed geometry. All geometry calculations happen
  in native compiled Cicada.
- The [example wrapper](../examples/vulkan-material/render.py) serializes
  that stream into the opt-in `CICMAT01` mesh format and creates a tiny
  deterministic 32×32 RGBA8 tile pattern. It does not transform or rasterize
  the scene.
- [Cicada vertex and fragment shaders](../examples/vulkan-material/shaders.cicada)
  use the new material stage profile. The vertex stage computes clip
  position and forwards tint, UV and normal. The fragment ABI receives a
  texel sampled at the interpolated UV, normalizes the interpolated normal,
  computes a directional Lambert term plus ambient light, and multiplies
  that intensity by the tint and texture RGB. Both shader stages compile
  into validated SPIR-V.
- The reusable Vulkan host allocates and uploads one texture, a sampler,
  descriptor set and vertex/index buffers. It executes three distinct
  indexed draw ranges in one render pass with a shared depth attachment.
  The same texture and pipeline are reused for all three objects and
  repeated frames.

The material sampler uses normalized coordinates, nearest filtering,
clamp-to-edge and base level zero. This milestone has per-object baked
camera-space transforms and per-vertex tints/normals; there is not yet a
general per-object uniform/material table, multiple textures, PBR lighting,
cast shadows, transparency, mipmapping or an on-screen swapchain. The
GPU host is still C11 with a checked file/API boundary.

## Verified result

On Mesa llvmpipe LLVM 19.1.7 (software Vulkan adapter, **device type CPU**)
the scene rendered at 480×320 with 72 vertices, 108 indices (36 triangles),
three draw commands and one uploaded texture. Three separate ranges and
one combined draw yielded identical RGB images; f32 and f64 also yielded
identical images on this scene. All 153,600 RGB pixels matched in these
checks. The PPM SHA-256 was:

```
e4f732c911fd849b467aa39ef25b136d6bd0f464ed4b6b16c9396abd4f789844
```

[Independent scene tests](../tests/test_vulkan_material_scene.py) check
35,888 pixel samples away from ambiguous projected edges and texture texel
boundaries, including 13,362 textured/illuminated samples using a separate
ray/box, nearest-texture and Lambert-light oracle (one byte tolerance per
channel). They also verify native mesh normals, resource range layout, and
single vs multi-draw equality. The numbers refer to this fixed scene and
test adapter, not absolute cross-GPU rasterization equality.

```sh
python3 -m unittest discover -s tests -p test_vulkan_material_scene.py -v
```

The native host builds with GCC 13.3, GCC 14.2 and Clang 19.1.7 with warnings
treated as errors and produced identical scene output. A compatibility
fix explicitly initializes the queue-family selection local that an older
hosted GCC diagnosed as possibly uninitialized; warning checks remain
enabled.

The [compute ray tracing example](gpu-raytrace.md) demonstrates a separate image-kernel path for ray-based cast shadows and reflections. No physical GPU speed or mobile support has been verified yet.
