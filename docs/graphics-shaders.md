# Checked GPU graphics shaders (Vulkan 1.1, experimental)

Cicada can compile a **real checked scalar vertex or fragment function**
to standard SPIR-V graphics stages. This is separate from native x64
execution, the existing x23 Vulkan compute backend, and the Wasm Canvas
prototype. It is a reusable shader interface: the stage's calculations
are authored in Cicada, not fixed substitute shaders or user-supplied
GLSL. Only the stage's reachable pure helper functions are emitted.

This guide describes the default **flat** color profile. For the
opt-in UV/normal and sampled-texture stage interface, see
[material shaders](material-shaders.md). The flat profile remains
byte-compatible with the earlier shaders.

## First vertex and fragment pair

[examples/gpu-graphics/scene.cicada](../examples/gpu-graphics/scene.cicada)
is a small perspective vertex shader and RGB fragment shader:

```text
:names
@1:vertex(x:d,y:d,z:d,red:d,green:d,blue:d)r(ddddddd)=r(ddddddd)(x*1.875,y*2.5,z*1.0256410256410255-0.5128205128205128,z,red,green,blue)
@2:fragment(red:d,green:d,blue:d)r(dddd)=r(dddd)(red,green,blue,1.0)
```

Build the two valid, standard Vulkan 1.1 modules:

```sh
python3 cicada.py gpu-shader examples/gpu-graphics/scene.cicada vertex \
  --stage vertex --precision f32 -o vertex.spv
python3 cicada.py gpu-shader examples/gpu-graphics/scene.cicada fragment \
  --stage fragment --precision f32 -o fragment.spv
spirv-val --target-env vulkan1.1 vertex.spv
spirv-val --target-env vulkan1.1 fragment.spv
```

The selector may be a standalone named alias (e.g. vertex), an
ordinary numeric ID (1 or @1), or a qualified project export such as
`app.vertex`. A packed AST supports its numeric ID (source aliases
are not stored in the wire format). Projects and local libraries are
checked using their ordinary pinned inputs. Graphics always enables
checked ownership. It accepts no unchecked/manual ownership mode.

The default `spirv` output invokes both `glslangValidator` and
`spirv-val`, targets Vulkan 1.1 and validates the returned stage
execution model and capabilities. Neither the build tools nor
Python are needed to load the resulting module into a Vulkan pipeline.
For inspecting the actual lowered shader, use `--format glsl` (does
not require those external tools). For embedding the already validated
module in C, use `--format header` and include `<stdint.h>`; the header
contains `cicada_vertex_spirv` or `cicada_fragment_spirv` and a stage-specific
`CICADA_VERTEX_REQUIRES_FLOAT64` or
`CICADA_FRAGMENT_REQUIRES_FLOAT64` capability flag. A build error,
unsupported source or missing validator leaves an existing destination
untouched. Input files cannot be overwritten.

## Exact stage interface / vertex buffer layout

Both precision profiles use the same ordinary Vulkan location and
float32 boundary ABI. Six consecutive binary32 scalars per input
vertex form a 24-byte stride:

| Stage | Input / output | Cicada mapping |
|---|---|---|
| Vertex input location 0 | vec3 xyz, three f32, offset 0 | x,y,z |
| Vertex input location 1 | vec3 RGB, three f32, offset 12 | red,green,blue |
| Vertex return r(ddddddd), fields 0–3 | gl_Position vec4 | homogeneous clip x,y,z,w |
| Vertex return fields 4–6 | smooth vec3 output location 0 | perspective-correct interpolant RGB |
| Fragment input location 0 | smooth vec3 RGB | red,green,blue |
| Fragment return r(dddd) | vec4 output location 0 | RGBA |

The two entries have exact signatures `(dddddd)r(ddddddd)` and
`(ddd)r(dddd)`. The returned record must be a **direct constructor**
on every returning branch: the graphics lowering interprets its
fixed fields as a value struct rather than allocating heap storage.
Helper functions take and return scalar `d` or `b` only. A source
record variable and arbitrary heap/reference access remain unsupported.

The provided perspective example uses camera-space x/y/z, **+Z
forward, +Y up**, with clip w=z. It maps its chosen near/far planes
to the ordinary Vulkan depth interval [0,w]. Standard clip processing,
triangle coverage, interpolation, culling, depth testing and color
attachment encoding are performed by the graphics pipeline, not this
compiler. A renderer can use a negative-height viewport to convert
y-up to screen y-down. A model-view transformed flat xyz array from
Geometry3D can feed the host vertex packing step. Do not divide by
clip w on the CPU if you are using the shader's perspective transform
and perspective-correct interpolation.

The compiler does not assume a particular attachment format or
color space; the host configures those. The input example expects
finite coordinates and RGB values; the shader author is responsible
for suitable finite clip output and intended fragment color values.

## Explicit numeric profiles

A precision argument is **mandatory**. There is no silent change to
the normal Cicada native binary64 type or to an existing program.

- **`--precision f32`** is the explicit portable graphics profile.
  In this shader compilation only, `d` operations and local values use
  GLSL float (binary32). Each source literal is rounded to finite f32
  at compile time; literals overflowing f32 or nonzero values
  underflowing to zero are rejected. This profile intentionally has
  different rounding from executing the same source natively with
  ordinary binary64 `d`. Vulkan's basic Shader capability suffices;
  the compiler rejects a generated f32 module with Int64/Float64
  capabilities. No shaderInt64 or shaderFloat64 feature is required.
- **`--precision f64`** retains binary64 scalar arithmetic and literals
  inside the stage. The external f32 input values widen to binary64,
  and output fields narrow explicitly to f32 for the standard
  graphics interface. These modules can request Float64 and the
  host must enable the actual required shaderFloat64 feature.
  Int64 is never supported by the graphics v1 subset.

The generated arithmetic helpers mark add/subtract/multiply/divide
results `precise` so the offline compiler emits NoContraction
decorations for these operations. It does not silently substitute a
fused multiply-add. Actual device rules for floating-point divide,
sqrt, rounding, signed zero, denormals and NaN payloads can differ.
Neither profile promises bit-identical floating results across
devices or CPU execution; GPU floating invalid values are not CPU
process traps. Nonfinite or unrepresentable output coordinates can
produce unspecified clipping/interpolation behavior. Prefer the
explicit f32 profile on devices that do not expose shaderFloat64.

## Supported v1 source

The existing parser/type/ownership checker checks all source first.
The graphics compiler then admits only:

- scalar d/b parameters, locals, ordinary assignments, returns and
  structured if/else blocks;
- finite floating literals, boolean literals, add/subtract/multiply/
  divide, unary negation, sqrt, numeric/boolean comparisons, short
  circuit boolean operations, explicit d/b casts, and calls to pure
  nonrecursive scalar helper functions;
- the exact vertex/fragment entry signatures above and a direct
  fixed result-record constructor at each entry return.

Use decimal floating literals (e.g. 1.0, not an integer converted
through d(1)). There is no graphics shader i64 type or implicit
selection of an integer width. Arithmetic helpers are bounded by the
compile-time call graph (no cycles, max depth 32, 64 reachable
functions, 4,096 nodes per function and 8,192 expanded nodes).
All calls are pure scalar operations and cannot access shared mutable
state, runtime services or memory. Loops, native syscalls, heap or
array operations, arbitrary record values/field access, print,
extern/FFI, arbitrary texture operations, storage/uniform buffers,
push constants, derivatives, arbitrary varyings, fragment discard,
depth writing, blending policy, and multiple render targets are not
implemented by the flat shader compiler. The distinct opt-in
[material profile](material-shaders.md) supplies one explicit
base-level sampled texture and UV/normal varyings. Neither profile
silently translates or replaces unsupported operations.

This is a small stage ABI that lets graphics hardware execute actual
authored Cicada vertex/fragment logic. It is not automatic offload of
native programs, a complete shading language, a portable GPU runtime
for arbitrary Cicada code, or a guarantee of graphics hardware
availability.

## Verification

Run:

```sh
python3 -m unittest discover -s tests -p test_graphics_shader.py -v
```

The tests check the exact vertex/fragment location interface, genuine
typed helper/branch arithmetic, precision and finite-literal rules,
SPIR-V f32 versus f64 arithmetic capabilities and literal words,
NoContraction, checked source/packed deterministic bytes, linked
project exports, stage-specific C headers, bounded compilation,
unsupported-effect rejection, input-overwrite prevention and missing
validator failure. When the optional tools are installed, the actual
SPIR-V artifacts are compiled and validated. The prior x23 compute
shader compilation/validation paths and native targets remain
separate. Offline SPIR-V validation is not a frame-rate measurement
and does not establish execution on a physical GPU.
