# An end-to-end Cicada Vulkan mesh scene

Cicada's native Geometry3D package, Star Thought's [graphics-shader compiler](graphics-shaders.md),
and a [reusable Vulkan resource bridge](vulkan-mesh.md) now work together in one offscreen
pipeline. This is the first graphics backend, not a complete game engine.

## Run

On Linux x86-64 with Python 3.12+, a C11 compiler, Vulkan headers/loader,
`glslangValidator`, `spirv-val` and a compatible Vulkan graphics driver:

```sh
python3 examples/vulkan-mesh/render.py /tmp/cicada-vulkan.ppm
```

Hardware-class integrated/discrete GPU selection is the default. On a test
machine without a physical GPU, explicitly opt into software execution:

```sh
python3 examples/vulkan-mesh/render.py /tmp/cicada-software.ppm --allow-software
```

Optional `--precision f64` requests binary64 shader arithmetic (requires
the adapter's shaderFloat64 feature). The default demo explicitly selects
`f32` shader arithmetic, with binary32 vertex and varying data. Native
Cicada `d` remains binary64. `--repeat 30` repeats draw/copy/wait with the
same allocated resources, and `--device N` selects one reported adapter.
Outputs are new PPM files. Both options leave execution and output on the
chosen local adapter; neither makes software Vulkan into a physical GPU.

## What runs where

1. [Cicada mesh preparation](../packages/apps/vulkan-mesh.cicada) uses the
   ordinary native compiler and pinned Geometry3D package to create the box,
   rotate it, and transform its indexed vertices into camera space.
2. The [example host wrapper](../examples/vulkan-mesh/render.py) only packs
   the native numeric stream and flat face colors into the reusable binary
   mesh format; it invokes the shader and bridge builds and reads no private
   assets. No transform or rasterization math is duplicated in Python.
3. [Cicada vertex and fragment functions](../examples/gpu-graphics/scene.cicada)
   compile into validated Vulkan vertex and fragment SPIR-V modules. The
   vertex function computes perspective clip-space position, and the fragment
   function computes the output RGBA color.
4. The native C bridge submits indexed triangles, lets the actual Vulkan
   graphics pipeline clip, rasterize, interpolate and depth-test them, then
   copies the color and depth images to reusable host-visible buffers. The
   renderer binary embeds the shaders at build time rather than loading
   arbitrary shader input at execution.

The shader math is authored in Cicada. The graphics API and resource
management are provided by the native Vulkan bridge; directly borrowing
Cicada arrays as Vulkan pointers is not yet implemented. Python and the
offline shader tools are not required by the built native runner.

## Verification

The 192×144 scene uses 24 face-colored vertices (shared within faces),
36 triangle indices, and twelve triangles. On **Mesa llvmpipe
LLVM 19.1.7, device type CPU**, the 32-bit and 64-bit shader images both
matched the existing native CPU graphics scene byte-for-byte across all
27,648 RGB pixels. PPM SHA-256:

```
b317cbbcee0545b002447027357996661679dd82facc26d50f3c691cd71bbef2
```

An independent continuous ray/box oracle checks 27,057 pixels away from
ambiguous projected-edge boundaries; see
[the integration test](../tests/test_vulkan_mesh_scene.py). Exact full
frame identity is a measured result for this scene and adapter, not a
guarantee across different GPU rasterization precision rules.

```sh
python3 -m unittest discover -s tests -p test_vulkan_mesh_scene.py -v
```

Neither physical GPU speed, mobile Vulkan drivers, nor window presentation
is verified by the software-adapter run. The [material profile](vulkan-material-scene.md) adds a sampled texture,
lighting and multiple draw ranges. Further uniform/descriptor layouts, draw
submission without synchronous readback and a window/swapchain layer
remain future work.
