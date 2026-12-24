# Allocation-free vector values

The named-source frontend supports fixed binary64 vectors for geometry,
lighting and numerical code. Star Thought lowers them to ordinary scalar
local values and parameters before checking, packing and optimization.
There is no hidden heap allocation, array handle, runtime vector library,
or new packed opcode for these operations.

```text
:names
@1:distance(a:v3,b:v3)d=length(a-b)
@0(){
 a:=v3(3.0,4.0,0.0);
 origin:=v3(0.0);
 unit:=normalize(a);
 axis:=cross(a,v3(0.0,0.0,1.0));
 !distance(a,origin),unit.x,unit.y,axis.x,axis.y;
 ^0;
}
```

Run the [example](../examples/vector-values/geometry.cicada):

```sh
python3 cicada.py run examples/vector-values/geometry.cicada -O3 --ownership checked
```

Expected values: 5, about 0.6, about 0.8, 4, -3 (one binary64 value per line).

## Shapes and value semantics

- `v2`, `v3`, `v4` take exactly 2, 3 or 4 `d` lanes, or one `d`
  argument splatted to all lanes. Write `v3(1.0,2.0,3.0)` or
  `v3(0.0)`; explicitly convert integer inputs with `d(i)`.
  Constructor expressions evaluate once, left to right. A splat
  evaluates its expression only once.
- Declare local vectors with `p:=v3(...)` or `p:v3=...`.
  `p.x`, `p.y`, `p.z`, `p.w` read lanes available in that shape;
  `p.x=...` and `p.x+=...` update a lane. Assignment copies values,
  not pointers. Reassignment and aliasing permutations observe the old
  complete RHS, so `p=v3(p.z,p.x,p.y)` is well-defined.
- Same-width vectors support elementwise `+`, `-`, `*`, `/`, and
  unary negation. Multiplication with a `d` scalar works on either side;
  vector/scalar division works on the vector's right. Other mixed-shape,
  comparison, modulo or scalar/vector division operations are rejected.
- `dot(a,b)` multiplies matching lanes and adds the results in ascending
  component order, left-associated.
- `cross(a,b)` is the standard 3D cross product for two `v3` values.
- `length(v)` is `s(dot(v,v))`. `normalize(v)` divides each lane by
  that length, computed once. No hidden zero-length fallback, epsilon,
  overflow-resistant scaling or alternative math: native ordinary IEEE
  operations apply (zero normalization yields NaN lanes; callers that
  need another behavior should guard length).
- Scalar loops and branches work normally. Side effects, argument order,
  and short-circuit conditions are preserved. Pure lane updates can be
  sunk into destination scalar slots only if no later lane would observe
  an overwritten value. Vector copies use no aggregate ownership.
- Builtin names are contextual: an existing declared function alias named
  `dot`, `cross`, `length`, `normalize`, or `v2/v3/v4` keeps its
  existing meaning.

## Function boundary and backend support

Scalar-return functions can accept vector parameters, e.g.
`@1:distance(a:v3,b:v3)d=length(a-b)`. Each is passed by value and
flattened to consecutive ordinary `d` parameters at the ABI. Local
named and numeric calls use the original source vector shape. Packed
files contain the checked scalarized AST; module exports/imports and
foreign interfaces use the ordinary flattened scalar ABI. When calling
an imported function, pass the individual components explicitly.
Generic specialization and named source patching retain exact vector
parameter grouping: a patch cannot silently replace a vector parameter
with unrelated scalar arguments.

Vector return signatures, vector arrays, dynamic lane indexing,
swizzles, vector equality, and vector foreign declarations are not yet
supported. Use explicit components or an ordinary record at a needed
aggregate return boundary. That record follows the existing allocation
and ownership rules; only local vector values and flattened parameters
are allocation-free. This is a checked source-language value facility,
not yet a hardware SIMD type or general register-vector ABI.

Native and reference C backends receive the exact same scalarized AST.
The f32 and f64 GPU image/graphics profiles can compile the same
vector expressions where their existing scalar stage and safety
restrictions allow; the explicitly selected floating profile governs
arithmetic, rather than silently changing native precision.

## Verification

```sh
python3 -m unittest discover -s tests -p test_named_vectors.py -v
```

These checks exercise legacy callable names and packed identity, no
aggregate operations in pure vector code, scalarized parameters,
generics, copy/alias/evaluation order, splats, lazy conditions, native
O0/O3 and reference C, diagnostic failures, guarded source patches,
linked flattened ABI, and actual validated f32/f64 image shader
source/packed parity when the Vulkan shader tools are installed.
