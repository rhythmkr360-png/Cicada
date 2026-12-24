# Geometry3D: native vector, matrix and indexed-mesh foundations

`geometry3d@0.1.0` is a standalone, locally pinned Cicada package for
3D applications. The `vec3`, `mat4` and `mesh3` modules are plain authored
Cicada, not new opcodes, foreign functions, renderer-specific optimizer
rules, or external code. Existing standard-library packages and locks
are unchanged.

Run the complete checked cube camera example:

```sh
python3 cicada.py run packages/geometry3d.nproj --ownership checked
python3 cicada.py test packages/geometry3d.nproj --ownership checked
```

It generates a box with eight vertices and twelve outward-facing
triangles, applies rotation and nonuniform scale, computes world-space
bounds and face normals, builds a view and perspective matrix, then
projects camera-space vertices into normalized device coordinates.
The world bounds are `[-1,-2,-1]` to `[1,2,1]`; eight of eight points have
valid projection. A valid projection is **not** a frustum/occlusion
visibility determination.

## Adopt the package

Copy [packages/geometry3d](../packages/geometry3d/) beneath your project's
root. Pin the exact package in the ordinary project descriptor:

```json
{
  "format": 1,
  "modules": {"app":{"id":0,"file":"app.cicada"}},
  "packages":{"geometry3d":{"path":"geometry3d/geometry3d.npkg","version":"0.1.0"}}
}
```

After reviewing the dependency, run `python3 cicada.py lock app.nproj
--ownership checked` and keep the generated lock. An ordinary build
verifies the pinned files without changing the lock.

```text
:names
:use vec3;
:use mat4;
:use mesh3;
@0()i{
 using a:=r(ddd)(1.0,0.0,0.0);
 using b:=r(ddd)(0.0,1.0,0.0);
 using n:=vec3.cross(a,b);
 !n[0],n[1],n[2]; # 0, 0, 1
 using model:=mat4.translation(0.0,0.0,5.0);
 using local:=mesh3.box_vertices(1.0,1.0,1.0);
 using world:=mesh3.transform(model,local);
 using bounds:=mesh3.bounds(world);
 !bounds[0],bounds[3],bounds[6]; # true, 4, 6
 ^0;
}
```

All aggregate-returning functions allocate **fresh owned results**.
Use `using` in checked ownership mode or explicitly release each owner
exactly once. Read-only arguments are borrowed; `transform_into` and
`project_into` exclusively borrow caller-owned output buffers and do
not retain them. Input and output arrays must be separate in checked
mode. Older source and packed/linked project formats remain unchanged.

## Coordinate and matrix conventions

The world/view coordinate axes are right-handed with **+X right, +Y up,
+Z forward** in camera space. Positions are homogeneous column vectors.
A matrix is an array of 16 binary64 cells, row-major: entry (row,column)
is `m[4*row+column]`. Translation goes in indices 3,7,11. Multiplication
`mat4.mul(a,b)` represents applying `b` first, then `a`.

The perspective projection maps `w=z_camera>0` to normalized device
coordinates (NDC), x/y in [-1,1] for in-frustum points, depth in [0,1]
for near through far (ordinary binary64 rounding):

```text
[ fx  0   0            0                ]
[ 0   fy  0            0                ]
[ 0   0   far/(far-near) -near*far/(far-near)]
[ 0   0   1            0                ]
```

`fx` and `fy` are positive focal scales, for example
`fy=cot(fovY/2)` and `fx=fy/aspect`; callers provide them. Projection
divides x/y/z clip values by w. The library does not perform triangle
clipping or viewport conversion. A screen renderer can transform NDC
to pixels, converting y-up to screen y-down. For a renderer that
projects camera-space vertices itself, compose and transform with
separate owners:

```text
using model_view:=mat4.mul(view,model);
using camera_xyz:=mesh3.transform(model_view,positions);
```

Do not project twice. The compatible camera-space format is the
same flat xyz array used below.

Rotations follow the right-handed sign convention. The constructors
accept `cos(theta)` and `sin(theta)` rather than calling a hidden or
unchecked trigonometry provider. For example,
`mat4.rotation_z(0.0,1.0)` is a +90° rotation.

## Vector API

A vector is a fixed typed record `r(ddd)(x,y,z)`. Here V denotes that
exact record type, d denotes binary64.

| Function | Result | Semantics |
|---|---|---|
| `vec3.add(a:V,b:V)`, `sub(a,b)` | V | Componentwise +/− |
| `vec3.scale(a:V,k:d)` | V | Scalar multiply |
| `vec3.dot(a:V,b:V)` | d | Ordered dot product |
| `vec3.cross(a:V,b:V)` | V | Right-hand cross product |
| `vec3.lerp(a:V,b:V,t:d)` | V | `a+(b-a)*t`; no t clipping |
| `vec3.length2(a:V)` | d | Ordinary dot(a,a), may overflow or underflow |
| `vec3.length(a:V)`, `length_xyz(x:d,y:d,z:d)` | d | Scaled Euclidean norm |
| `vec3.distance(a:V,b:V)` | d | Scaled norm of component differences |
| `vec3.unit(a:V)`, `unit_xyz(x:d,y:d,z:d)` | r(bddd) | Success + normalized xyz, or false and +0s for zero/nonfinite input |
| `vec3.finite3(x:d,y:d,z:d)` | b | All components finite |
| `vec3.max_abs(x:d,y:d,z:d)` | d | Greatest absolute component; finite input precondition |

The scaled norm/unit forms divide by the greatest absolute component
before squaring. They handle finite subnormal and large inputs without
the normal unscaled-squares underflow/overflow. A norm outside binary64
range may still be infinite; nonfinite norm input has ordinary IEEE
arithmetic behavior. The checked `unit` result never treats a zero,
infinite or NaN input as a usable direction. Ordinary ordered
component arithmetic is not promised to be exactly rounded beyond
binary64, and distance subtraction itself can overflow.

## Matrix API

M denotes a D array with length 16; invalid-shape matrix constructors
or operations returning D return a fresh empty D. Except explicitly
noted finite checks, ordinary arithmetic follows binary64 semantics.

| Function | Result / contract |
|---|---|
| `mat4.identity()` | Identity M |
| `mat4.translation(x:d,y:d,z:d)`, `scale(x,y,z)` | M, empty for nonfinite inputs |
| `mat4.rotation_x(c:d,s:d)`, `rotation_y(c,s)`, `rotation_z(c,s)` | M, supplied cosine and sine must be finite; callers provide a genuine pair for a true rotation |
| `mat4.mul(a:M,b:M)`, `transpose(a:M)` | M, invalid length → empty |
| `mat4.finite(m:M)` | b, length 16 and all finite |
| `mat4.affine(m:M)` | b, finite and final row exactly (0,0,0,1) |
| `mat4.apply(m:M,v:V,w:d)` | r(bdddd), shape status + homogeneous x,y,z,w; use w=1 for points, w=0 for directions |
| `mat4.project(m:M,v:V)` | r(bddd), projection status + xyz NDC; requires finite positive clip w and finite divided xyz |
| `mat4.look_at(eye:V,target:V,up:V)` | M, world to +Z-forward camera; empty on coincident eye/target, degenerate up/forward or nonfinite required intermediates |
| `mat4.perspective(fx:d,fy:d,near:d,far:d)` | M, positive fx,fy,near and far>near; empty on nonfinite or unrepresentable coefficients |
| `mat4.orthographic(left:d,right:d,bottom:d,top:d,near:d,far:d)` | M, strictly increasing finite extents (near may be negative), empty on nonfinite/unrepresentable scale or translation |

`look_at` uses normalized forward = target−eye, right = up×forward,
and corrected up = forward×right. It rejects degenerate directions;
nearly parallel input is inherently ill-conditioned in binary64.
`project` returns false and zero xyz if shape, positive w or finite
output requirements fail. Points outside the NDC bounds can still
have a true status. Near/far clipping and back-face culling belong
to the renderer, not the projection status.

## Indexed-mesh API

Position arrays are flat D arrays of xyz triples. Index arrays are flat
I arrays of zero-based triangle triplets (no implicit triangle strip).
Indices must be in [0,vertex_count). No per-vertex owner is needed for
batch transforms, projection or face-normal generation.

| Function | Result / contract |
|---|---|
| `mesh3.positions_valid(p:D)` | b, length divisible by 3 (does not check finite values) |
| `mesh3.valid(p:D,indices:I)` | b, both shapes and all indices valid; empty is legal |
| `mesh3.transform_into(m:M,p:D,out:D)` | i, affine shape/matrix and equal lengths → vertex count; -1 and **no writes** if invalid |
| `mesh3.transform(m:M,p:D)` | Fresh transformed D, empty if invalid or there are no vertices |
| `mesh3.project_into(m:M,p:D,out:D,ok:B)` | i, finite m, equal xyz lengths, B count=vertices; valid projection count or -1 and **no writes** on invalid shape/matrix |
| `mesh3.bounds(p:D)` | r(bdddddd), status, min xyz, max xyz; false + zeros for empty/nonfinite/bad shape |
| `mesh3.face_normals(p:D,indices:I)` | D, one unit xyz per triangle in winding order; empty for invalid indices/shape, +0 xyz for degenerate or nonfinite computed edge differences |
| `mesh3.box_vertices(hx:d,hy:d,hz:d)` | D, centered box of eight vertices; finite nonnegative half-extents only (zero is degenerate but valid); invalid empty |
| `mesh3.box_indices()` | I, fresh 36-index array for exactly the box vertex ordering |

Box vertex j uses the x/y/z signs in bits 0/1/2 respectively
(0 = −half extent, 1 = +half extent). Faces are two outward-wound
triangles each, order **−Z, +Z, −X, +X, −Y, +Y**. This stable order
allows one color/material per triangle, or per face by triangle/2.

The affine batch path resolves matrix coefficients once, visits each
vertex once, and writes directly into the caller's buffer. Binary64
nonfinite vertex coordinates or overflow in affine arithmetic propagate
normally; the finite bounds and projection functions explicitly
report invalid data. For project-into, a valid shape is checked before
writing; each invalid vertex is written as three +0s with a false
mask cell, rather than leaving stale data. The count is the number
of true mask cells. `project_into` does not require an affine matrix.
Face normals prevalidate the indices, scale edge vectors before
crossing, and normalize the resulting normal, so large/small finite
edge magnitudes do not by themselves overflow unscaled squares.
It does not merge vertices, create smooth vertex normals, or recover a
normal from already nonfinite/rounded-away edge differences.

An empty result can represent valid empty geometry or an invalid
request; use the shape/status helpers and return codes when that
distinction matters. Explicitly invalid batch shapes leave both
caller-provided outputs unchanged.

## Verification and current boundaries

Eight embedded package tests and seven independent Python-oracle
regression tests cover a full indexed cube camera pipeline at every
native optimization level, checked packed/source byte identity,
optional C reference execution, 24 random general vector/matrix
pairs, random indexed faces and batch/point projection, subnormal and
huge vectors, NaN/infinity/degenerate camera inputs, empty and malformed
geometry, outward box normals, invalid output no-writes, and checked
borrow/lock rejection.

```sh
python3 -m unittest discover -s tests -p test_geometry3d.py -v
```

This is a native mathematical foundation, not a complete game or
rendering engine. No GPU execution is implied by a vector/matrix
operation. The scalar Wasm backend does not yet implement typed
aggregate allocation. Quaternions, general inverse matrices, skinned
meshes, texture/asset import, clipping, lighting, collision and scene
graphs can be built separately on these contracts.
