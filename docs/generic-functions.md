# Generic functions (reference frontend)

A single body can serve multiple element types without a runtime type tag. List the concrete types you want and give each one a permanent callable ID:

```text
@<i:21,d:22>(at)i{
 $2:=0;$3:=l($0);
 ~$2<$3{
  $4:=$2+($3-$2)/2;
  ?$0[$4]<$1{$2=$4+1;}:{$3=$4;}
 }
 ^$2;
}
```

This is a binary search: for `[1, 3, 3, 8]` the lower bound of `3` is index `1`, not the index of the second `3`. A missing key returns its insertion index; empty input returns zero. Use sorted integers or sorted non-NaN doubles. The compiler doesn't check whether input is sorted.

- `i:21` defines `@21(Ii)i` (integer array, integer key); `d:22` defines `@22(Dd)i` (double array, double key). Ordinary calls select the ID explicitly. Calling the integer version with a double is a type error, not an implicit conversion.
- Inside this declaration only, `t` means the selected scalar (`i`, `d`, or `b`); `a` means an array of it (`I`, `D`, or `B`). Use these in signatures, typed locals, `t(value)` casts, `a(length)` allocation, or a flat record field such as `r(ti)`. Inferred locals and operator rules are unchanged. `self(args...)` calls the current specialization, including in a recursive body. In numeric source, other functions and templates are called by their concrete numeric IDs. The optional [named-source mode](readable-source.md) additionally permits a template to call another named template with `.t`, which selects the caller's concrete element type at compile time.
- List one to three distinct element types, each bound to a different, positive, canonically spelled numeric ID. A signature must actually use the parameter. Aliases share the ordinary function/test ID namespace. Projects use the same per-module ID range and namespace remapping as before, and can export concrete aliases independently.
- Every listed variant is checked, even with no callers. A template using ordered comparison can declare `i` and `d`, not `b`. Checked ownership applies to each concrete signature and body: an array returned by a new allocation can transfer to the caller, but a borrowed array parameter cannot be freed or returned as an owner. This is not a way to reinterpret a raw handle.

The compiler specializes **parsed AST type positions**, not strings. It emits standard format-1 Niral functions and regular typed calls. IDs do not depend on call order. No boxed values, dynamic dispatch, or new instructions are introduced. The same executable bytes as equivalent handwritten functions are possible because the backends see exactly the same trees. You still pay for the concrete versions kept by ordinary backend reachability. A family can be larger than a single concrete function.

## Build and edit

```sh
python3 niral.py run examples/generic-search.nr --ownership checked
python3 niral.py pack examples/generic-search.nr -o /tmp/search.nb
python3 niral.py inspect examples/generic-search.nr 21
python3 niral.py edit-context examples/generic-search.nr 22
```

The example prints `1, 3, 5, 0, 1, 4` on six separate lines. `index` and `inspect` report the concrete signature alongside `generic.element`, `generic.local_ids` and the shared source digest. `edit-context` also returns the original template, linked IDs and the union of affected in-source test IDs under `generic`; its ordinary top-level call graph is for the selected concrete ID. Tiny output puts the shared edit scope in a comment so runnable output stays parseable. In a project, use an exported name as you would for a non-generic function. Local package locks still apply.

To patch shared **source**, use `patch FILE ID --definition '<entire @<...> declaration>' --expect <generic.source_sha256>`. The type/ID list and its order must stay the same. The compiler validates all siblings and callers before writing once; an expression or a one-variant replacement is rejected. A packed file has **no template source**: `unpack` produces independent concrete definitions, and `patch` on one packed ID changes only that concrete function. Keep the original `.nr` to retain shared editing and provenance.

## Scope and evidence

This is one explicit scalar type parameter, not general Rust-style generics: there is no call-site inference, traits, user-defined generic types, multiple type parameters, dynamic dispatch or generic FFI prototype. Basic arrays and flat records can contain the scalar parameter; arrays of arrays and nested records remain unsupported. The native stage-1 frontend does not parse this syntax. The optimizing reference frontend checks and lowers it to ordinary Niral.

In the [example](../examples/generic-search.nr), the search declarations alone use **93 UTF-8 bytes versus 168** for [the two handwritten definitions](../benchmarks/generic-functions/concrete.nr) after stripping lexical whitespace and comments (44.64% fewer). Both yield the same 111-byte packed library and the same executable with the demo caller at `-O0/-O1/-O2/-O3/-Os`. No model-token, runtime speedup or whole-project percentage follows from this example. The tests compare 220 integer/double queries to Python's independent `bisect_left`, as well as checking concrete C/native results and rejected types/borrows.

Run `python3 -m unittest discover -s tests -p test_generic_functions.py` for these tests. To compare against the exact previous compiler and recheck recorded historic artifacts, install the suite's ordinary native/SPIR-V tools and use `python3 benchmarks/generic-functions/verify.py --baseline <previous-checkout> --output /tmp/verification.json`. See the [recorded receipt](../benchmarks/generic-functions/verification.json).
