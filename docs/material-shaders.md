# Textures, interpolated normals and authored material lighting

The Vulkan 1.1 graphics compiler now has an opt-in **material profile**:
a real sampled texture, UV and normal varyings, and checked Cicada
vertex/fragment functions. The existing color-only
[flat graphics profile](graphics-shaders.md) remains the default and
produces the same shader artifacts as before. This feature does not
alter native Cicada types, packed formats or the x23 compute backend.

## Build a material shader

[examples/gpu-graphics/material.cicada](../examples/gpu-graphics/material.cicada)
contains an ordinary perspective vertex function and an authored
fragment function with diffuse lighting and texture tint. Compile
both stages with an explicitly chosen precision and material profile:

```sh
python3 cicada.py gpu-shader examples/gpu-graphics/material.cicada vertex \
  --stage vertex --profile material --precision f32 -o material.vert.spv
python3 cicada.py gpu-shader examples/gpu-graphics/material.cicada fragment \
  --stage fragment --profile material --precision f32 -o material.frag.spv
spirv-val --target-env vulkan1.1 material.vert.spv
spirv-val --target-env vulkan1.1 material.frag.spv
```

Both stages use the same profile. The compiler rejects a mismatched
entry signature, unknown profile, unsupported source, unvalidated
stage or incorrect interface before replacing an artifact. As with
flat shaders, a source alias or numeric ID selects an entry; packed
ASTs use a numeric ID. `--format glsl` shows the actual generated
GLSL. `--format header` embeds the validated SPIR-V in C and adds a
stage-specific `CICADA_VERTEX_MATERIAL_PROFILE` or
`CICADA_FRAGMENT_MATERIAL_PROFILE` marker.

`--precision f32` is an explicitly selected shader arithmetic
profile; all native `d` arithmetic still uses binary64. The material
f32 vertex and fragment modules require only the baseline Shader
capability, not shaderInt64 or shaderFloat64. The optional f64
profile preserves binary64 arithmetic internally, widens the f32
inputs/texels, narrows f32 outputs and requires the actual Float64
capability. Device-dependent floating behavior and the precision
limitations in the [flat shader guide](graphics-shaders.md) apply
unchanged. No automatic CPU fallback or hardware-GPU claim is made.

## Material ABI and resource binding

Each material vertex contains **eleven f32 values**, tightly packed
at a 44-byte stride. Attributes are:

| Location | Format | Offset (bytes) | Authored input |
|---|---|---:|---|
| 0 | vec3 | 0 | x,y,z camera position |
| 1 | vec3 | 12 | red,green,blue vertex tint |
| 2 | vec2 | 24 | u,v normalized texture coordinates |
| 3 | vec3 | 32 | nx,ny,nz camera-space normal |

The vertex function's eleven `d` inputs and direct twelve-field
returned record are:

```text
@1:vertex(x:d,y:d,z:d,red:d,green:d,blue:d,u:d,v:d,nx:d,ny:d,nz:d)r(dddddddddddd)
```

The fields are clip xyzw, RGB, UV, normal XYZ, in that exact order.
Clip xyzw is written to gl_Position. Smooth varying output location
0 carries RGB (vec3), location 1 carries UV (vec2), and location 2
carries the normal (vec3). Rasterization interpolates them
perspective-correctly. The vertex shader has no bound texture or
other descriptor.

The graphics pipeline must bind a **combined image sampler2D at
descriptor set 0, binding 0** for fragment shading. Immediately before
invoking the authored fragment function the generated stage performs
one explicit base-mipmap-level sample:

```glsl
vec4 cicada_texel = textureLod(cicada_texture, cicada_uv, 0.0);
```

This is a specified material-profile graphics resource operation;
it is not an external native function, hidden lighting equation,
hardcoded image, or a substitution for the user's fragment code.
The native renderer host supplies the texture and sampler. The
sampled four channels are f32 at the graphics stage boundary,
regardless of arithmetic profile.

The fragment receives twelve `d` inputs:

```text
@2:fragment(red:d,green:d,blue:d,u:d,v:d,nx:d,ny:d,nz:d,tr:d,tg:d,tb:d,ta:d)r(dddd)
```

The first eight are the interpolated RGB, UV and normal; the final
four are the sampled RGBA. The returned four fields are the
fragment RGBA at output location 0. The fragment is free to use
or ignore any of these values, calculate color, adjust alpha,
or implement its own lighting. Both profiles always use a direct
fixed returned record, not an allocation.

The compiler checks not only the shader execution model and
optional capabilities but the actual SPIR-V f32 location widths,
resource/descriptor shape, single explicit 2D sampled-image
operation and f32 LOD constant zero. Unexpected resources, image
operations, location widths, or descriptor bindings are rejected.

## Lighting and texture interpretation

The companion material rendering path uses linear RGBA8 UNORM
texture data with nearest, clamp-to-edge sampling and no mipmap
chain initially. The shader ABI itself does not secretly flip V,
convert sRGB to linear, or impose colors; resource format, sampler
state, alpha blending and attachment encoding are host choices.
Authors should ensure valid finite coordinates, normals, UV and
clip output. Texture coordinates outside the unit square are
handled according to the bound sampler addressing mode.

Normals are ordinary interpolated vectors and need not remain unit
length across a face. The example explicitly computes a normal
length, an ambient term and a clamped directional Lambert factor:

```text
strength:=0.2;
len2:=nx*nx+ny*ny+nz*nz;
?len2>0.0{
 diffuse:=-nz/s(len2);
 ?diffuse>0.0{
  ?diffuse>1.0{diffuse=1.0;}
  strength+=0.8*diffuse;
 }
}
^r(dddd)(red*tr*strength,green*tg*strength,blue*tb*strength,ta);
```

With +Z forward, the example light direction is toward the camera
(−Z). A front-facing normal gives full diffuse intensity, a
back-facing or perpendicular normal contributes only ambient.
The user can change this direction and shading equation in
Cicada. The compiler does not insert normalization, lighting,
specular highlights, tone mapping or alpha blending automatically.

The same material shader can shade many scene objects: geometry,
UVs, normals and individual tints are input data. Different
objects can refer to regions of a texture atlas or use a distinct
descriptor binding per draw where the renderer supports it.
The compiler does not create a scene graph, sort draw calls or
manage GPU resources itself. The existing Geometry3D library can
prepare camera-space mesh positions and normal data for the native
Vulkan host.

## Current limits and verification

This foundation has one sampler per material fragment and one
explicit base-level sample at the interpolated UV. Vertex logic
may transform the UV before interpolation; arbitrary fragment
UV lookups, multiple samplers, texture arrays, mip selection,
anisotropic filtering policy, physically based material graphs,
storage images and bindless descriptors are not part of this
profile. The flat and material ABIs are intentionally distinct.
As with flat shaders, native arrays/heap, foreign calls, loops,
runtime effects, integer shader arithmetic and general uniforms
are rejected.

Run the focused checks from the repository root:

```sh
python3 -m unittest discover -s tests -p test_material_shader.py -v
python3 -m unittest discover -s tests -p test_graphics_shader.py -v
```

The six new focused tests cover the exact input/varying/sample
order, f32/f64 SPIR-V capability/correct descriptor/explicit LOD
validation, deterministic source versus packed generation, stage
and profile rejection, malformed resource/interface instruction
rejection, old flat default/explicit output parity, rejected unsafe
source and missing validator failure. An independent binary64
native oracle exercises the actual authored tint, sampled channel
inputs and directional lighting at multiple normals/colors, not a
separate hidden shader implementation. All six pre-existing flat
compiler tests pass as well. Real Vulkan host execution is tested
separately; offline shader validation is not a frame rate or
physical GPU test.
