# Checked portable GPU image kernels (Vulkan 1.1)

Cicada can compile a user-authored two-dimensional **per-pixel image function**
directly into a reusable Vulkan compute SPIR-V module. Pixel shading, ray
intersection, shadows, reflections and filters are authored in Cicada scalar
functions, not built-in workload-specific code. This is separate from the
x23 compute ABI, flat/material graphics stages and native compiler.

## Getting started

[examples/gpu-image/gradient.cicada](../examples/gpu-image/gradient.cicada)
reads three scene weights and shades a gradient:

```text
:names
@1:pixel(x:i,y:i,width:i,height:i,scene:D)r(dddd){
 sum:=0.0;
 for j in l(scene){sum+=scene[j];}
 ^r(dddd)((d(x)+0.5)/d(width),(d(y)+0.5)/d(height),sum/3.0,1.0);
}
```

Compile the entry, explicitly selecting arithmetic precision and fixed scene
length:

```sh
python3 cicada.py gpu-image examples/gpu-image/gradient.cicada pixel \
  --precision f32 --scene-count 3 -o gradient.spv
spirv-val --target-env vulkan1.1 gradient.spv
```

The default validated SPIR-V output requires glslangValidator and spirv-val.
`--format glsl` emits the actual generated shader without external SDK tools.
`--format header` embeds the validated module as C uint32_t words
`cicada_image_spirv` with exact scene-count and Float64 requirement macros.
An invalid input, failed validation or missing tool leaves old artifacts
untouched. Checked ownership is always enabled.

A selector is a named source alias, numeric stable ID (optional @ prefix),
or qualified project export. Packed ASTs retain numeric IDs; ordinary
linked projects and libraries are supported. Only the pixel entry and its
reachable scalar helpers are emitted.

Build and run the corresponding native Vulkan host:

```sh
work=$(mktemp -d)
python3 gpu/build_image_runner.py examples/gpu-image/gradient.cicada pixel \
  --precision f32 --scene-count 3 -o "$work/renderer"
python3 -c 'import struct,sys;open(sys.argv[1],"wb").write(struct.pack("<3f",0.15,0.45,0.9))' "$work/scene.f32"
"$work/renderer" --allow-software "$work/scene.f32" "$work/gradient.rgba" 65 37
```

The host requires the Vulkan loader/driver and build tools. The explicit
software permission is for testing with a software Vulkan adapter; no
automatic CPU fallback. Output is raw RGBA8 bytes. See also the
[authored ray-trace scene](../examples/gpu-raytrace/scene.cicada) for primary,
shadow and reflected rays using external sphere data.

## Fixed interface

The entry has exactly the signature `(iiiiD)r(dddd)`, containing integer
x, y, width and height, and a borrowed read-only scene array. Its return
on every path is a direct fixed RGBA record constructor; the stage lowers
the four scalar fields into a value struct, not a heap allocation.
Pixel (0,0) is top-left; x increases across the row and y down the image.
Use x+0.5 and y+0.5 for a pixel-center sample.

| Vulkan resource | ABI |
|---|---|
| Compute local size | 64 × 1 × 1, flattened row-major pixels |
| Set 0 binding 0 | Read-only std430 f32 scene array, stride 4 B |
| Set 0 binding 1 | Write-only std430 uint32 RGBA8 output, stride 4 B |
| Push constants | u32 width (offset 0), height (4), scene_count (8), base (12) |

Dimensions are positive, max 16,384 each, at most 16,777,216 total
pixels. The host can split dispatches using a base pixel offset.
The shader guards the limits, exact scene count, descriptor lengths,
base and invocation tail before any read/write. Checking the
invocation against total−base before addition prevents index wrap.
The host must also check the dimensions, scene contents/byte length,
buffer and dispatch limits. The shader performs no writes for invalid
parameters, not a native runtime trap.

Scene count N is an explicit compile-time contract, from 0 through
1,048,576 f32 entries (4 MiB). The host scene file is N consecutive
little-endian IEEE binary32 values, exactly 4*N bytes. N=0 uses an
empty file and a nonzero-sized sentinel buffer; no scene access is
admitted by the compiler. `l(scene)` is the fixed declared length,
and every scene access must be proved inside [0,N). Helpers can
receive already-read scalar d/b values, but may not receive or
modify the scene array.

## Arithmetic and output precision

The precision choice is mandatory; ordinary native i and d are
unchanged. This is a separate explicit shader ABI:

- f32 maps d literals, locals and arithmetic to binary32, rejecting
  overflow/nonfinite literals and nonzero literals that underflow to
  zero. Generated modules require only the baseline Shader capability,
  not shaderInt64 or shaderFloat64.
- f64 widens f32 input scene values, retains binary64 shader arithmetic
  and uses the same explicit f32 output boundary. The host must enable
  the shaderFloat64 capability as required. Neither profile uses Int64.
- Native i operations lower to signed32 only after conservative proof
  of every operand and intermediate staying in signed32, preserving
  admitted native i64 arithmetic exactly. The coordinate and dimension
  ranges are externally guaranteed by the wrapper. Arithmetic +, −, ×,
  negation, comparisons, and i/b casts use the proof; integer division
  and remainder additionally require nonnegative dividend and positive
  divisor. A guarded d-to-i cast is admitted only for a local whose
  finite truncation result is proved inside signed32 in the selected
  precision profile. It truncates toward zero, like the native cast;
  values outside the proved subset are rejected at compile time.
  Explicit casts to d from bounded i/b and conversions to b work.

Each output field converts explicitly to f32, then NaN or a nonpositive
value maps to 0, values ≥1 map to 255, and intermediate values map to
floor(f32(f32(x*255)+0.5)). The arithmetic uses separate precise
temporaries, not fused multiply-add, and packs R in bits 0–7, G 8–15,
B 16–23, A 24–31. Floating divide, sqrt, NaN payloads, denormals and
rounding may vary across GPU devices; stage profiles are not a promise
of bit-identical CPU or cross-device floating arithmetic.

## Bounded loops and checked source

Image kernels support pure reachable scalar d/b helpers, proved i
locals, floating constants, arithmetic, comparisons, explicit d/b
casts, sqrt, short-circuit booleans, assignments, and structured
if/else. Flow-sensitive interval analysis refines direct local numeric
comparisons on the corresponding branch (including lazy &&, ||, ! and
continuing paths after a return). A write invalidates the old floating-point
fact, and joins keep only conservative ranges covering all continuing paths.
An arbitrary value-dependent memory access or cast still fails closed.

For example, a scene cell can encode a data-dependent offset. First
snapshot the float, then guard the conversion and the final integer
offset before reading:

```text
:names
@1:pixel(x:i,y:i,width:i,height:i,scene:D)r(dddd){
 indexValue:=scene[0];
 ?indexValue>=0.0&&indexValue<d(l(scene)){
  index:=i(indexValue);
  ?indexValue==d(index)&&index>=0&&index<l(scene){
   ^r(dddd)(scene[index],0.0,0.0,1.0);
  }
 }
 ^r(dddd)(0.0,0.0,0.0,1.0);
}
```

This requires a nonempty fixed scene. Fractional values normally truncate;
the equality test explicitly rejects fractional metadata when exact integer
indices are required. Values in the scene are f32, so consecutive integers
through 16,777,216 are exactly representable; the fixed scene-count limit
is smaller still. Cast guards are interpreted in the selected shader
precision: in f32, the bound `2147483647.0` rounds UP to 2^31, so an
inclusive comparison against it is **not** a proof of a valid signed32 cast.
Use the strict bound `value<2147483648.0`. False ordered floating-point
comparisons alone do not establish a finite range (NaN may cause them to be
false). Two true finite bounds, or appropriate equality, are needed.
The analysis does not infer arbitrary arithmetic relations, runtime lengths,
or array-content properties. Invalid scene metadata can be handled explicitly
in the source, without an unchecked cast or memory read.

A counted loop must have an exact initial counter and fixed stable
exclusive upper bound with one direct unconditional +1 update,
including the ordinary literal counted-for lowering. The compiler
checks integer intervals for each abstract iteration and the
continuing/final update; it does not unroll the emitted shader.
Nested bounded loops work within the expanded work limits. Limits:
256 fixed iterations per loop, 262,144 expanded checked AST
operations per function, 2,097,152 auxiliary guard-proof operations,
32 call-depth, 64 reachable functions, 4,096 nodes per function and
8,192 expanded call-graph nodes. The larger bounded work limit supports
moderate stackless scene traversal with nested leaf tests. A fixed
traversal loop can carry a changing cursor and execute work only when its
source guards establish a valid active index. It does not certify that
metadata encodes a valid hierarchy or that the chosen step budget visits
every object; validate those conditions in the scene builder and shader.
These bounds reject unproved integer overflow and uncontrolled loop work,
not a sandbox or frame-time guarantee.

Unbounded or runtime-dependent trip counts, recursion, scene writes,
unproved indices or casts, array allocation, record locals, arbitrary GPU
resource declarations, native effects/FFI/prints, textures,
synchronization and arbitrary storage writes are not supported.
Existing x23 and graphics shader paths are unchanged.

## Verification

```sh
python3 -m unittest discover -s tests -p test_image_shader.py -v
```

Eleven focused tests cover the guarded resource/layout ABI,
actual f32/f64 SPIR-V and source/packed byte equality, empty/max
scene counts, bounded nested and loop-carried index proof, guarded
dynamic scene offsets and float-to-int conversions, mutation/branch
joins, precision rounding and unproved bounds, expanded work budget,
malformed SPIR-V descriptor/stride/local-size defensive rejection,
linked project helper calls and non-overwriting failure.
With the optional Vulkan SDK/adapter the test suite also renders an
18-pixel scene per eligible precision profile and compares every RGBA byte
against an independent oracle, including fractional offsets, negative and
out-of-range metadata and arithmetically generated NaN/Inf. The inspector
checks exact read-only f32 and write-only uint32 buffer types, stride, push
layout and 64-lane compute mode in addition to spirv-val. This is ordinary
compute-shader ray tracing, not a hardware ray-tracing extension or a
physical-GPU performance claim.
