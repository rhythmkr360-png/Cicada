# Native triangle BVH: a reusable acceleration structure

The local [bvh@0.1.0 package](../packages/bvh/) is ordinary authored
Cicada. It builds a deterministic bounding-volume hierarchy (BVH) over
indexed triangles, and provides stackless nearest-hit traversal. This is
a CPU-built acceleration structure, not an opaque Vulkan acceleration
structure or hardware ray-tracing pipeline. Its flat export is suitable
for a portable [Vulkan compute-image](vulkan-image.md) shader to traverse.

## Use the package

Include the package under the project root and pin it in the normal
project descriptor:

```json
{
  "format": 1,
  "modules": {"app":{"id":0,"file":"app.cicada"}},
  "packages": {"bvh":{"path":"bvh/bvh.npkg","version":"0.1.0"}}
}
```

Run the existing lock and checked ownership workflow, for example:

```sh
python3 cicada.py run packages/bvh-demo.nproj --ownership checked
```

The [demo](../packages/apps/bvh-demo.nr) constructs one triangle,
builds and validates the scene, and reports hit ID 0, distance parameter
2, barycentric coordinates (0.25,0.25), one node test and one primitive
test. A typical app builds the scene once, casts many rays, and only
rebuilds when geometry changes.

```text
:names
:use bvh;
@0()i{
 using p:=D(9);p[3]=1.0;p[7]=1.0;
 using ix:I=map j in 3:j;
 using colors:D=map j in 3:1.0;
 using tree:=bvh.build(p,ix,colors);
 ?bvh.valid(tree){
  using hit:=bvh.trace(tree,0.25,0.25,-2.0,0.0,0.0,1.0,0.0,100.0);
  !hit[1],hit[2],hit[5],hit[6];
 }
 ^0;
}
```

### Public API

* `bvh.build(positions:D,indices:I,colors:D)D` accepts flattened xyz
  triples, a triangle list of integer indices, and flattened per-face
  linear RGB triples in [0,1]. Every index must reference a vertex and
  even unused positions must be finite in [-10^6,10^6]. Maximum 196,608
  vertices and 32,768 triangles. Degenerate/duplicate triangles are
  legal; degenerate triangles do not intersect rays. Invalid input
  returns a fresh owned zero-length D array; an empty valid scene has
  two zero header cells. No caller-owned inputs are modified.
* `bvh.valid(scene:D)b` checks the entire flat scene: exact header
  sizes, finite ordered bounds, preorder binary subtree/escape structure,
  parent containment, contiguous leaf coverage, triangle containment,
  finite normalized colors, and a unique original ID for each
  primitive. It allocates one temporary Boolean ID array. Validate an
  externally loaded scene **once before tracing it**; output from
  `build` meets these invariants by construction. Keep the scene
  unchanged during tracing.
* `bvh.trace(scene:D,ox:d,oy:d,oz:d,dx:d,dy:d,dz:d,tmin:d,tmax:d)r(bidddiii)`
  searches a ray `origin+t*direction` for the closest hit in the
  inclusive interval [tmin,tmax]. Origin/direction components finite
  in [-10^6,10^6], direction not all zero, 0 ≤ tmin ≤ tmax ≤ 10^12.
  Direction is not implicitly normalized: t is the ray parameter,
  only Euclidean distance when direction has unit length.
  Returns a fresh owned record; the caller does not allocate a traversal
  stack. Fields are:

| Index | Type | Meaning |
|---|---|---|
| 0 | b | valid ray/header and visited-node metadata |
| 1 | i | original triangle ID, -1 on miss |
| 2 | d | hit t, or tmax on valid miss |
| 3 | d | barycentric u (weight of B), 0 on miss |
| 4 | d | barycentric v (weight of C), 0 on miss |
| 5 | i | visited AABB nodes |
| 6 | i | triangle intersection tests |
| 7 | i | leaf-order triangle slot, -1 on miss |

Invalid ray/header or visited metadata returns false and miss sentinels
(t=0, counters describe work performed before rejection). Trace bounds
its cursor and every visited leaf range defensively; it **does not
repeat the full O(n) topology/containment validation per ray**.
An externally edited tree might be malformed even if a particular
ray reports true; call `valid` on that tree before use.
Intersection tests use binary64 slab AABB and double-sided
Möller–Trumbore triangle math. Exactly parallel directions are handled
without division by zero in the slabs. The t interval includes grazing
boundaries; exact equal computed t ties select the smallest original
triangle ID. Near floating-point shared edges and near-degenerate
geometry can differ with arithmetic rounding/precision. This is not
a watertight triangle intersection guarantee.

## Tree build and traversal

The builder precomputes one triangle AABB and centroid triple per
primitive. At each internal node it chooses the largest centroid extent
(X wins exact ties, then Y, then Z), uses deterministic stable bottom-up
merge sort of that primitive range on the selected coordinate, and
splits the resulting range at its median. This remains balanced when
all centroids coincide. Leaves store 1–4 original triangles, in the
sorted leaf order. The builder precomputes exact node count from the
balanced split and allocates the final flat array once; bounds, order
and merge scratch are allocated once as O(n) temporary arrays. There
are no per-node/per-triangle aggregate allocations. Sorting each internal
range independently costs at most O(n log² n), not linear-time build.
The balanced recursion depth is O(log n); the current maximum of
32,768 triangles bounds the build recursion. Surface-area heuristic
(SAH), parallel build/refit, instancing and dynamic scene updates are
not implemented.

Traversal checks each AABB with the current best hit t as the far bound.
A missed AABB jumps to its escape link, skipping its entire subtree.
A hit internal node descends to the next preorder node. A hit leaf
checks only that leaf's primitives, then follows its escape. No stack,
primitive sorting, copying or per-node allocation is needed per ray.
The traversal does not dynamically reorder children according to ray
direction, so this is a deterministic correctness-first basic BVH.
Worst-case overlapping geometry can still require checking every
node and primitive. Counters report actual visits and intersection
tests, not an estimated speedup.

### Flat scene layout

The D array uses binary64 cells in native Cicada. To send it through
the compute-image Vulkan host, serialize every scalar as a little-endian
binary32 cell; the shader's fixed scene-count argument must be the exact
number of cells below. The bounded coordinates/IDs fit the supported
binary32 range; all header and index metadata are exact binary32
integers. Monotonic rounding preserves the enclosure relation between
converted vertex positions and bounds, though geometric intersection
results can differ from binary64 near numerical boundaries.

Header (2 cells):

| Offset | Value |
|---|---|
| 0 | node count N |
| 1 | triangle count M |

Node array starts at offset 2 with 9 cells per node:

| Relative offset | Value |
|---|---|
| 0–2 | AABB minimum x,y,z |
| 3–5 | AABB maximum x,y,z |
| 6 | escape node index (exclusive end of subtree) |
| 7 | first leaf-order triangle slot (0 for internal nodes) |
| 8 | leaf triangle count 1–4, or 0 for internal nodes |

Root index is 0, root escape is N. A leaf's escape is its index+1.
An internal node's left child is its index+1; the left child's escape
is the right child's index; the right child's escape is the parent's
escape. Every escape is strictly increasing from its own node.
Leaf ranges exactly cover triangle slots [0,M) in preorder order.

Triangle array starts at offset `2+9*N` with 13 cells per triangle:

| Relative offset | Value |
|---|---|
| 0–2 | A x,y,z |
| 3–5 | B x,y,z |
| 6–8 | C x,y,z |
| 9–11 | linear R,G,B |
| 12 | original triangle ID |

Total scalar length is **2 + 9*N + 13*M**. Input mesh remains indexed
for compact source representation; the export deliberately expands
each triangle's positions for simple GPU data access. No pointers,
native addresses or opaque handles cross the scene boundary. A GPU
shader must still check metadata and every dynamic read according to
the compute-image compiler's rules (because a separately supplied
scene file might not be trusted). This format does not require any
hardware ray-tracing extensions or shaderInt64.

## Verification

```sh
python3 -m unittest discover -s tests -p test_bvh.py -v
```

Four tests passed on the native Linux x86-64 host. Independent recursive
topology validation compared every node's exact enclosing bounds and
every leaf primitive's position, color and original ID. A 71-triangle
random scene with intentional duplicates and 160 random/targeted rays were checked
against exact rational plane intersection and Gram-matrix barycentric
oracles. Cases include duplicates/opposite winding, degenerate triangles,
ray misses, malformed topology, invalid input/ray bounds, inclusive
t endpoints, exact tie order, and coincident centroids. Native
O0/O1/O2/O3/Os, packed-input native binaries and C reference outputs
agreed. The generated scene was deterministic across repeated builds.

A separate generated **4,096-triangle grid / 256 hit rays** demonstrates
acceleration in primitive-test counts:

| Work | Count |
|---|---:|
| Brute-force triangle tests (all triangles per ray) | 1,048,576 |
| BVH actual triangle tests | 1,024 |
| BVH actual AABB node visits | 5,376 |
| Additional off-grid miss | 1 node, 0 triangles |

The same nearest IDs, t and barycentrics were verified on native
O0/O3, packed and C. The separated test geometry is favorable to this
balanced BVH, and **1,024× fewer triangle checks is not a 1,024× wall-time
speedup or display FPS claim**. Overlapping or poorly partitioned scenes
may prune far less. The GPU example uses a separate actual compute
shader and driver; CPU BVH verification does not establish hardware GPU
or RT-core performance.
