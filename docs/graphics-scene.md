# Native 3D rendering with Cicada packages

Cicada can now assemble a small CPU rendering pipeline using ordinary
Cicada code and two local, pinned libraries. **This is a graphics
foundation, not a complete game engine or a physical-GPU benchmark.**

- [`geometry3d@0.1.0`](geometry3d.md): reusable vectors, matrices, cameras and mesh transforms.
- [`gfx@0.1.0`](gfx.md): projection, indexed triangle drawing and a color/depth buffer.

No graphics-specific change to Star Thought's instruction emitter is
required. The normal Linux x86-64 native compiler builds the same checked
library code that the C reference backend can execute. Libraries are
independent of app source and their dependency bytes are pinned in
[the scene lock](../packages/graphics-scene.nlock).

## Render the example

From the repository root:

```sh
python3 examples/graphics-scene/render.py /tmp/cicada-box.ppm
```

Open the PPM image in an image viewer that supports PPM, or convert it with
an image tool of your choice. The script writes a new file, not an existing
one. Python only invokes the compiler and converts the printed pixel stream
to PPM; geometry, projection, rasterization and depth testing run in the
compiled Cicada executable.

The [scene](../packages/apps/graphics-scene.cicada) builds a rotated box
from eight corners and twelve indexed triangles. Different face colors
make self-occlusion visible. The model matrix applies yaw, pitch and
translation in order. Its vertices are then transformed once, projected,
and drawn using `mesh_camera`, which clips across the near and far planes. This is the common coordinate convention shared by both packages:
+Z forward, +Y up, row-major matrices acting on column vectors, screen y
down, and depth from 0 (near) to 1 (far).

For other scenes, reuse the same library operations with different vertices,
triangle indices, face colors and camera transforms. Keep a color buffer,
a depth buffer and vertex scratch arrays for reuse instead of allocating for
each triangle. The convenience box constructors and clipping draw call reduce
the example application from 654 to 379 o200k tokens (653 to 378 cl100k)
compared with its initial equivalent explicit index and projection code; the
rendered PPM bytes are unchanged. This counts source only, not library context,
model reasoning or billing. Reproduce with
[the comparison script](../benchmarks/graphics-scene/verify.py)
(`--tokens` requires the optional development dependency tiktoken). The project uses opt-in checked ownership to catch conflicting
borrows and missing releases.

## Verification and scope

```sh
python3 -m unittest discover -s tests -p test_graphics_scene.py -v
```

The integration test compares the 192×144 image across native O0, native O3
and the C reference backend, checking all 27,648 pixels. A separate
continuous ray/box intersection oracle verifies over 26,000 pixel centers
away from ambiguous fixed-point edges. Neither test requires a GPU.

This first foundation uses flat RGB colors and CPU rasterization. The [Vulkan mesh scene](vulkan-mesh-scene.md) adds an experimental
offscreen hardware-class adapter path using a separate native bridge. Hardware
graphics presentation, textures and UVs, programmable material/lighting
pipelines, scene graphs, advanced GPU resource scheduling, animation and physics
integration remain separate work. The existing
[experimental Vulkan compute path](vulkan-kernels.md) is not a hardware
rasterizer, and the [scalar Wasm Canvas target](wasm.md) cannot yet compile
these array-based packages. Do not infer GPU throughput, mobile support or
game FPS from this example.
