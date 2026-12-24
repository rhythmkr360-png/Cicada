# Allocation-free vector values

The named-source frontend supports fixed binary64 vectors for geometry,
lighting and numerical code. Star Thought lowers them to ordinary scalar
local values and parameters before checking, packing and optimization.
Local vector operations and internal named vector-helper calls do not
implicitly allocate arrays or records. There is no runtime vector library
or new packed opcode. The ordinary retained record boundary for an
internal vector helper is explained below.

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

## Internal vector-return helpers

A named-source helper may return `v2`, `v3` or `v4`. The compiler
expands each same-module named or numeric call into fresh scalar locals:
all arguments evaluate once, left to right, then the selected function
body runs once and its returned lanes are evaluated in order. No
implicitly allocated record, per-lane recomputation or hidden output
buffer is used along that call path. Calling with a vector parameter
passes its value; assigning a parameter cannot change the caller's local.

```text
:names
@1:reflect(dir:v3,normal:v3)v3=dir-2.0*dot(normal,dir)*normal
@0(){
 ray:=v3(1.0,-2.0,3.0);
 out:=reflect(ray,v3(0.0,1.0,0.0));
 !out.x,out.y,out.z;
 ^0;
}
```

Expression bodies, scalar locals, ordinary loops, local vector
assignments, nested helper calls and structured early returns outside
loops are supported. Each return must have the declared vector width;
all paths must return. The compiler rejects a recursive call cycle
through a vector helper, including cycles involving scalar functions,
and rejects returns inside its loops, managed local owners and rolling
loans. Bounded expansion rejects helpers above 8,192 lowered AST nodes,
more than 32,768 expansion nodes in a caller, or more than 16 nested
vector-helper expansions; it does not silently fall back to allocation.

A helper can read a typed borrowed array or record directly (e.g.
`@2:rgb(scene:D)v3=v3(scene[0],scene[1],scene[2])`). Supply a named
local of the same type, declaring its type if inference cannot establish
it. The helper may read a parameter with indexing or `l(param)`, but
cannot rebind, release, write or pass it to an ordinary function. Every
aggregate parameter must have at least one direct read in the expanded
body. Nested vector helpers with the same read-only restriction can be
expanded. The checker sees those original-position reads, including
bounds, dead-owner and rolling-loan checks. Local aggregate owners are
not supported in the helper; ordinary scalar calls can still have
their own explicit effects. A scalar argument may be evaluated before
these reads, including a preceding call that updates the array.

This is a **local source feature**, not a new public multi-register ABI.
The helper retains its original numeric function ID, flattened
parameters and an ordinary `r(dd...)` return definition in the packed
AST for inspection, stable symbol identity and unpack/repack. Its
same-module source calls have already been expanded, so that retained
definition is not invoked by those calls; the executable may still
contain unused record/runtime code. Named project exports and direct
calls from a separate source file to such a helper are rejected. Use a
scalar or explicit record wrapper for a public/imported or GPU-stage
interface. If deliberately calling the retained numeric function from
a packed library, its displayed ordinary record return allocates and
must be owned/released under existing record rules. No existing
record semantics or binary tags have changed. The scalar-only Wasm
backend cannot yet accept the retained record definition.

Source edit-context tracks the original helper and the declarations
whose expanded bodies depend on it. A guarded edit can update these
derived trees without rewriting their source text; a patch cannot
change a helper's vector shape into an ordinary record signature.
Packed inspection shows the actual flattened record ABI, not the
source-only vector metadata.

Vector arrays, dynamic indexing, swizzles, vector equality, vector
foreign declarations and cross-module vector returns are not supported.
Local vector values may benefit from the compiler's normal scalar and
SIMD optimizations; the syntax itself does not imply a particular
hardware register layout.

See [vector-return helper benchmarks](../benchmarks/vector-return-helpers/)
for the measured room and numerical recurrence comparisons. These are
workload-specific full program measurements, not a general C++ speed
or AI-token billing guarantee.

Native and reference C backends receive the exact same scalarized AST.
The f32 and f64 GPU image/graphics profiles can compile the same
vector expressions where their existing scalar stage and safety
restrictions allow; the explicitly selected floating profile governs
arithmetic, rather than silently changing native precision.

## Verification

```sh
python3 -m unittest discover -s tests -p test_named_vectors.py -v
python3 -m unittest discover -s tests -p test_vector_returns.py -v
```

These checks exercise legacy callable names and packed identity, no
aggregate operations in pure vector code, scalarized parameters,
generics, copy/alias/evaluation order, splats, lazy conditions, native
O0/O3 and reference C, diagnostic failures, guarded source patches,
linked flattened ABI, and actual validated f32/f64 image shader
source/packed parity when the Vulkan shader tools are installed.

Vector-return checks also cover single-evaluation argument order,
nested helpers, structured returns, zero/multiple iterations,
component selection, lazy boolean and loop conditions, record-free
local call paths, borrowed input reads after side-effectful argument
evaluation, bounds/ownership failures, recursive and oversized
expansion rejection, generic helpers, guarded edits and dependency
retrieval, project wrapper exports, intentional packed record ABI,
and scalarized f32/f64 image SPIR-V equality when tools are present.
