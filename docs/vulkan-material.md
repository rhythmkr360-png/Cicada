# Vulkan materials: textures, lighting and multiple indexed draws

The [offscreen Vulkan host](vulkan-mesh.md) now has an opt-in **material**
profile, using a persistent RGBA8 texture image, staging buffer, combined
image sampler descriptor, extended vertex stream with UV coordinates and
normals, and multiple checked draws in one depth-tested render pass.
This does not alter the flat shader interface, flat mesh file, existing
C configuration structure, or existing CPU/Wasm backends.

The texture upload and graphics commands are genuine Vulkan operations.
Verified with the Mesa llvmpipe **software CPU adapter** (LLVM 19.1.7)
and Khronos validation; a physical GPU has not been tested. The host is
still an offscreen C resource manager, not a full game engine. Lighting
computations are authored in the shaders, not predetermined by the host.

## Build and run

Compile the material vertex and fragment functions with Star Thought's
graphics shader backend (see [the material shader example](../examples/gpu-graphics/material.cicada)):

```sh
python3 cicada.py gpu-shader examples/gpu-graphics/material.cicada vertex --stage vertex --profile material --precision f32 -o vertex.spv
python3 cicada.py gpu-shader examples/gpu-graphics/material.cicada fragment --stage fragment --profile material --precision f32 -o fragment.spv
python3 gpu/build_mesh_runner.py --material vertex.spv fragment.spv -o material-renderer
./material-renderer --list
./material-renderer --texture checker.tex scene.mesh scene.ppm 640 480
# Deliberate software test, three objects in one render pass:
./material-renderer --allow-software --texture checker.tex \
  --draw-range 0 36 --draw-range 36 36 --draw-range 72 36 \
  --repeat 5 scene.mesh software.ppm 640 480
```

This command assumes a mesh containing three 36-index triangle lists.
Supply a correctly formatted scene and texture using the binary formats
below. If no range is specified, draw the entire index list. The old
flat runner is still built without `--material` and does not accept
material mesh files or the texture option. Both profiles support ranges.

The shader input/output locations and descriptors are checked on the
same exact SPIR-V bytes the builder validates and embeds. The library
does not load arbitrary runtime shader files or grant descriptor access
to other memory. Only trusted shader code should be used; offline
validation is not a sandbox or a proof of termination.

### Material shader ABI

At both precision profiles (f32 portable or opt-in f64 arithmetic), the
Vulkan input/output interface uses **binary32**:

| Stage | Location | Value |
|---|---|---|
| Vertex input | 0 | vec3 position (camera xyz for the example) |
| Vertex input | 1 | vec3 linear RGB tint |
| Vertex input | 2 | vec2 normalized UV |
| Vertex input | 3 | vec3 normal, same coordinate space as lighting |
| Vertex output / fragment input | 0 | vec3 RGB |
| Vertex output / fragment input | 1 | vec2 UV |
| Vertex output / fragment input | 2 | vec3 normal |
| Fragment output | 0 | vec4 RGBA |

The vertex stage writes homogeneous `gl_Position`. Smooth
perspective-correct interpolation is performed by Vulkan. The only
resource admitted is exactly one fragment-stage **combined sampler2D**
at descriptor set 0, binding 0, float32 non-array 2D color image;
other descriptors, storage buffers, and push constants are still
rejected. The material profile compiler samples this texture at the
interpolated UV using explicit base level zero, and passes the four
texel components to the fragment function. Standard reviewed SPIR-V
modules matching this fixed ABI can also be embedded.

The sample Cicada fragment computes ambient plus directional Lambert
lighting from the interpolated normal, tint and sampled texel. It handles
zero-length normals explicitly. Different authored fragment math is
possible; host-side lighting is not baked in.

### Binary mesh and texture formats

Both files are little endian with exact lengths (no trailing bytes).
Material mesh:

| Field | Encoding |
|---|---|
| Magic | 8 ASCII bytes `CICMAT01` |
| Vertex count | uint32, 0–1,048,576 |
| Index count | uint32, 0–3,145,728; multiple of 3 |
| Vertex records | 11 binary32 floats per vertex: x,y,z,r,g,b,u,v,nx,ny,nz |
| Index records | uint32 triangle indices, each < vertex count |

Positions finite in [-10^12,10^12], linear RGB in [0,1], UV finite
in [-10^6,10^6], normal components finite in [-1,1]. The host does
not normalize normals; the authored shader may do so. The flat format
`CICMESH1` remains six floats per vertex and has its own API. No implicit
conversion between profiles.

Texture:

| Field | Encoding |
|---|---|
| Magic | 8 ASCII bytes `CICTEX01` |
| Width | uint32, 1–4096 |
| Height | uint32, 1–4096 |
| Texels | 4 unsigned bytes/texel RGBA, tightly packed rows from top to bottom |

The texture is RGBA8 UNORM (linear [0,1], not sRGB). UV origin (0,0) is
the first/top-left texel row. Both axes use nearest-neighbor filtering,
clamp-to-edge addressing, level zero, no mipmaps/anisotropy. Example:
a normalized UV (0.25,0.25) selects the top-left texel of a 2×2 texture,
(0.75,0.75) the bottom-right. UVs outside [0,1] clamp to the edge.
The CLI PPM drops alpha; the reusable C API retains RGBA and D32.
There is no blending or alpha cutout enabled by this host; alpha is
simply the stored fragment output (a shader's own behavior may vary).

### Multiple objects

Each `--draw-range FIRST_INDEX INDEX_COUNT` uses offsets/counts in
the **global** uploaded index list, not bytes or triangle counts.
Both values must be multiples of three and their complete bounded span
must fit in the uploaded list. Up to 1,024 ranges may be supplied.
Every nonempty range is submitted as a separate `vkCmdDrawIndexed`
inside one render pass, with shared clear, strict LESS depth and one
pipeline/texture. Ranges can be reordered, omitted, repeated, or empty;
the caller controls object ordering and visibility. The reusable
`cicvk_draw_ranges` also accepts zero ranges (clear-only). Validation
checks **all** ranges before changing frame state. Invalid later ranges
do not clear or partially draw the previous frame.

Objects carry positions/normals transformed by the caller, e.g. using
the Cicada [geometry3d](geometry3d.md) package. A single texture atlas and
per-vertex UV/tint can distinguish materials. This is not yet a scene
graph, per-object uniform transform, multi-texture binding or per-draw
pipeline selection.

## Reusable resource lifecycle

The existing [C header](../gpu/mesh_vulkan.h) exposes new types and
functions without changing old flat signatures:

```c
CicVkMaterialConfig cfg = {
    .mesh = {
        .width = 640, .height = 480,
        .vertex_capacity = 10000, .index_capacity = 30000,
        .device_index = -1, .allow_software = 0
    },
    .texture_width = texture_w,
    .texture_height = texture_h
};
char error[CICVK_ERROR_SIZE];
CicVkMesh *m = cicvk_create_material(&cfg, vertex_words, vertex_bytes,
                                    fragment_words, fragment_bytes, error);
if (m) {
    CicVkDrawRange objects[] = {{0, 36}, {36, 36}, {72, 36}};
    if (!cicvk_upload_material(m, vertices, nvertices, indices, nindices) &&
        !cicvk_upload_texture(m, texels, 4u*texture_w*texture_h) &&
        !cicvk_draw_ranges(m, 0x101620ffu, objects, 3)) {
        /* read actual RGBA/D32 with cicvk_read */
    }
    cicvk_destroy(m);
}
```

Set the existing shaderInt64/shaderFloat64 flags when needed by the
embedded modules (the build script detects them automatically).
`cicvk_list_material` checks the same feature/format/texture limits
as creation for the supplied configuration. Hardware-only selection
remains the default.

The material context allocates its mesh, texture, staging, image view,
sampler, descriptor layout/pool/set, graphics pipeline, framebuffer,
readback buffers, command pool/buffer/fence once. No per-draw
allocations. Texture upload copies exactly the specified tightly packed
RGBA bytes to mapped staging memory, flushes noncoherent memory,
transitions the optimal-tiled texture from undefined (first upload)
or shader-read-only (replacement) to transfer-destination, records
`vkCmdCopyBufferToImage`, and transitions to shader-read-only with
transfer-write to fragment-read synchronization. The fence is waited
before returning; later draws sample the same resident image. A draw
before texture upload is rejected.

Texture replacement of the same dimensions is supported indefinitely;
changing texture/frame dimensions or capacities requires a new context.
Invalid texture length changes neither the resident texture nor last
frame. Invalid vertex data or ranges similarly leave prior state intact.
The last successful frame remains readable until the next successful
draw. Vulkan API failures poison the context, as with the flat host;
destroy it. Destruction waits idle, releases descriptors/pipeline/
sampler/view/image and buffers in dependency order. Inputs are caller
owned and no pointer is retained after upload. This is synchronous,
one-context/one-thread C interoperation, not a new unsafe Cicada pointer
ABI.

The CLI JSON includes texture dimensions, separate texture-upload-copy-
wait wall time, range count and nonempty indexed draw commands per
frame. Repeated frames use one uploaded texture and mesh. As before,
draw timing includes submission, color/depth transfers and fence wait;
it is not a GPU timestamp or display FPS.

## Verification and scope

```sh
NIRAL_TEST_VULKAN_VALIDATION=1 python3 -m unittest discover -s tests -p 'test_vulkan*.py' -v
```

The six existing flat tests passed. Three additional material tests
passed on llvmpipe: exact 64×48 RGBA and D32 pixel-center oracle for
two independently lit, textured indexed quads (including texel alpha),
UV clamp, occlusion across separate ranges, subset/empty/reordered
draws, replaced texture, malformed late UV/range/texture preserving
resident state, file/ABI checks, repeated rendering, and validation
layer teardown with synchronization validation requested. A separate
actual Cicada-compiled f32 material shader run produced the correct
eight lit and ambient texel colors with two indexed draw commands over
three repeated submissions. See the integrated scene example for a
larger Cicada-authored geometry and material-shader test.

Still missing: physical GPU qualification, window/swapchain, indexed
materials and multiple texture bindings, bilinear/trilinear filter and
mipmap generation, sRGB conversions, blending, shadows, physically
based lighting, uniforms/push constants for per-object transforms,
instancing, asynchronous staging, and a complete renderer/engine.
