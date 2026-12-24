# Calling existing C libraries from Niral

The reference compiler can call fixed-signature C functions from existing shared
libraries on **hosted Linux x86-64 with glibc**. It writes an ordinary ELF with
eagerly resolved dynamic imports. No C source, system linker, headers, or
Python runtime are needed to run the produced executable.

## Try the system math library

A declaration binds a stable local function ID to a library and C symbol.
Use that ID in ordinary Niral calls, including expressions and in-source tests:

```text
@10(dd)d=extern("libm.so.6","hypot")
@0()i{!@10(3.0,4.0);^0;}
```

Here the C prototype is `double hypot(double, double)`. The example in
[examples/foreign-hypot.nr](../examples/foreign-hypot.nr) computes two survey
leg lengths and their sum:

```sh
python3 niral.py check examples/foreign-hypot.nr
python3 niral.py build examples/foreign-hypot.nr -o survey --allow-ffi 'libm.so.6:hypot(dd)d'
./survey
# 5
# 13
# 18
python3 niral.py test examples/foreign-hypot.nr --allow-ffi 'libm.so.6:hypot(dd)d'
# 2/2 passed
```

Quote the permit so your shell does not interpret its parentheses. Repeat
`--allow-ffi` for each distinct foreign prototype. The three parts are the
literal SONAME, the unmangled symbol, and the exact Niral signature.
Comparisons are case-sensitive. Changing even one argument type invalidates
the permit. All declarations, **even unused ones in linked modules**, must be
permitted before generating a native image. Optimized builds can omit an
unreachable adapter/library; source approval is deliberately stricter.
Unused permits are errors, catching typos and stale configuration.

`check`, `index`, `inspect`, `pack`, and `unpack` work without an allowlist or an
installed library: they inspect declarations, not native code. Permission is a
build argument, never embedded in source, a module, a package lock, or an
`.nb`. The compiler does not load the library during a build. The normal OS
loader must find every retained dependency and symbol when the executable
starts. A missing library/symbol is a **loader error before main**, not a
Niral trap during a call.

## Exact boundary

- `i` is signed C `int64_t`, **not** C `int` or an address. `d` is C `double`
  (IEEE binary64). Arguments and the return value must be one of these two.
  There may be zero through 64 arguments and exactly one scalar result.
- No pointers, spans, strings, buffer handles, records, callbacks, variadics,
  `void`, 32-bit integer/float arguments, or struct returns. Do not represent
  a pointer or a narrower C type as `i`. Where necessary, write a small,
  separately reviewed C wrapper exposing the supported scalar ABI.
- Foreign calls are effectful: Niral evaluates operands once, left-to-right.
  They may not run inside an x21/x22/x23 parallel worker or a GPU kernel.
  Niral does not check foreign memory or impose its ownership rules on C:
  `--ownership checked` rejects foreign declarations, including unused ones.
- Only the full reference compiler’s hosted direct native backend implements
  this feature. Not Windows, ARM, freestanding, C emission, or native stage1.
  Stage1 still self-rebuilds its supported subset; that does not imply stage1
  supports C imports.
- The compact opcode is appended to format 1. Existing scalar or aggregate
  declarations and historical packed programs keep their bytes. An old
  frontend does not understand the **new** foreign declaration opcode.

### Trust both the library and its actual prototype

This is native interoperation, **not a sandbox**. A SONAME may not contain a
directory, search path, or loader directive. The eventual library file,
transitive dependencies, initializers, and loader configuration are external
to the Niral package lock. Ordinary ELF search and symbol interposition
apply (including trusted environment settings such as `LD_LIBRARY_PATH` and
`LD_PRELOAD`); a permit is neither a content pin nor a guarantee that an
export came from one particular file. Do not run artifacts or libraries from
untrusted sources. C symbol tables do not describe parameter types. Check
the installed library's public C header before granting a permit; declaring
the wrong prototype has undefined behavior. The C callee must obey the
platform ABI, return normally, and not tamper with Niral runtime state or change floating-point control modes
across a call. Exceptions or longjmp
through Niral frames and entry back into Niral are unsupported. A library
can still use global state, perform I/O or terminate its host.

## How it crosses the ABI

For fixed scalar prototypes, the [System V AMD64 calling convention](https://gitlab.com/x86-psABIs/x86-64-ABI/-/blob/master/x86-64-ABI/low-level-sys-info.tex) assigns integer and floating arguments independently: six integer registers, eight SSE registers, then
stack slots in source order. Niral's typed private ABI agrees on those
registers but uses a different layout for overflow arguments. Its smaller
backend uses a descending slot vector for *all* arguments. Each adapter
repackages the correct slots, aligns the stack at the call, and returns the
result according to the active private ABI. For typed callers it preserves the
eight additional XMM registers that Niral treats as nonvolatile but C may
overwrite. This is a correctness-first bridge; no zero-overhead or speed
claim is implied.

[Tests](../tests/test_foreign_abi.py) cover an independently compiled shared
library, mixed/spilled parameters, maximum arity, signed-zero/NaN payloads,
caller register preservation, stack alignment, call ordering, loader failures,
malformed input, legacy compatibility and the authorization boundaries.
See the [reproducible verification record](../benchmarks/foreign-abi/verification.json).
