# Niral v0.7 language rules

[Generic functions](generic-functions.md) add a scoped scalar parameter `t`, its array `a`, and a `self(...)` call to the current specialization. Only templates accept those tokens. Each declared concrete variant is type-checked by the usual rules before packing or lowering.

An opt-in [readable source mode](readable-source.md) begins with `:names` and accepts `@id:alias(name:type,...)returnType`, lexically scoped local names, local compound assignment and named family calls. The grammar below describes the original numeric mode; both lower to the same concrete numeric AST. The stage1 compiler keeps the original subset.

## Lexical grammar

Whitespace is optional where tokens are not ambiguous. The source is UTF-8 but grammar tokens are ASCII. A hash begins a comment until newline except inside a string literal. A double-quoted string literal uses JSON escapes and allocates a mutable UTF-8 byte buffer. Function/slot IDs are unsigned decimal integers from 0 through 2147483647. Numeric constants are decimal i64 integers or finite decimal f64 literals, including exponent notation. A decimal point requires digits on both sides. Negative numbers use unary negation; the special minimum-i64 literal is accepted.

```
program  = { (function | template) [ ";" ] }
template = "@" "<" variant { "," variant } ">" "(" { type } ")" type body
variant  = scalar ":" positive_canonical_id
function = "@" id "(" { type } ")" type body
         | "&" id body
body     = "=" expr | block
type     = scalar | array | record
scalar   = "i" | "b" | "d"
array    = "I" | "B" | "D"
record   = "r" "(" scalar {scalar} ")"
block    = "{" { stmt } "}"
stmt     = "$" id ":" [ type ] "=" expr ";"
         | "$" id "=" expr ";"
         | "$" id "[" expr "]" "=" expr ";"
         | "^" expr ";"
         | "!" expr ";"
         | call ";" | runtime_call ";" | "f" "(" expr ")" ";"
         | "?" expr block [ ":" block ]
         | "~" expr block
         | block
call     = "@" id "(" [expr {"," expr}] ")"
runtime_call = "x" id "(" [expr {"," expr}] ")"
expr     = postfix | unary | binary
postfix  = primary { "[" expr "]" }
primary  = number | string | "T" | "F" | "$" id
         | call | runtime_call | scalar "(" expr ")" | "s" "(" expr ")" | "(" expr ")"
         | array "(" expr ")" | record "(" [expr {"," expr}] ")"
         | ("l" | "f") "(" expr ")"
unary    = ("-" | "!") expr
```

Operator precedence from low to high: ||, &&, == !=, < <= > >=, + -, * / %, unary. Binary operators associate left; unary operators bind right. The lexer matches multi-character operators first.

## Types and checks

* i: int64_t, signed 64-bit integer. All integer literals are i.
* b: bool. Only T/F or expressions yielding b.
* d: double, IEEE-754 binary64 on supported mainstream platforms. Decimal/floating constants are d.
* I, B, D and r(…): [typed scalar arrays and flat structural records](typed-aggregates.md), with checked element access and explicit release. The reference frontend's [checked ownership mode](checked-ownership.md) additionally verifies moves, call-scoped borrows and releases across branch and loop paths.

There are no implicit type conversions. Explicit casts use i(), b(), d(). Conversion from d to i truncates toward zero, traps for NaN, infinity and out-of-range values. Conversion to b uses zero false and nonzero true; b to i/d converts to 0/1. i to d may lose integer precision.

Numeric operations require two operands of the same numeric type. Equality accepts same-type scalar operands; ordered comparison is numeric only. && and || require b and short-circuit. Evaluation is left-to-right, including function arguments. Function calls can have effects via printing, buffer allocation and runtime operations.

Function and test IDs share a global namespace; function IDs are stable, not derived from positions. @0 must have signature @0()i if present and is required to build/run an executable. @0 and tests cannot be called. Parameter slots are $0, $1, etc. Slots can be reassigned. Block-local slots are lexically scoped, cannot shadow a visible slot, and require initialization. Branch-local slots disappear after leaving the branch. Every block-bodied function must return on all statically recognized paths. Loops are conservatively assumed to exit; provide a return after them. Unreachable statements are rejected.

Tests use &ID and return b. Tests are built into a separate native runner; each true result passes, false fails. The runner exits 1 for at least one failure. A native trap exits 70.

## Arithmetic

Addition, subtraction, multiplication and unary negation on i wrap modulo 2^64, using unsigned operations and native bit reinterpretation, not undefined signed C overflow. Integer division by zero and MIN_I/-1 trap. Remainder by zero traps and MIN_I%-1 = 0. Signed division truncates toward zero. Floating operations use ordinary C double arithmetic; they can yield infinity/NaN at runtime. Native floating precision may depend on target platform/compiler. Non-finite literals cannot be stored directly. The v0.4 intrinsic s(d) returns the IEEE binary64 square root; a negative input produces NaN, and signed zero is preserved. Direct native code emits SQRTSD; the C reference uses sqrt from libm.

Exit status @0 returns i in 0..255. Any other value traps. Printing outputs one line, decimal integer, 17-significant-digit double or true/false. Raw pointer access is not exposed; checked buffer access is described below.

## AI context workflow

The packed file has no semantic variable or function names. An external optional ID dictionary (see examples/demo-symbols.json) can document what each stable ID means. It is not required to compile or run. Retrieve only the signature, code, dependency IDs and sidecar entry needed for a task; use full index/inspect for digests and call graph, tiny forms for concise context.

## Portability

The [Niral-written stage1 compiler](self-host-v07.md) handles source and packed input with tighter limits and no optimization or full reference CLI. Typed aggregate syntax and its additive wire codes require the reference frontend; stage1 does not yet support them. The rules below describe the full language.

The binary format uses little-endian binary64 values and portable integer varints. The direct backend uses x86-64 registers and SSE2 scalar double instructions; the optional C backend assumes a mainstream platform with 64-bit two's-complement int64_t and binary64 double. A native executable targets the selected operating system and processor. There is no VM or sandbox.

## Memory, files and explicit composition

See [runtime-v06.md](runtime-v06.md). Memory and strings use checked integer handles; all runtime signatures are explicitly checked. The legacy runtime accepts raw integer handles. Typed aggregate references use separate source and packed signatures with compiler-checked field layouts; see [typed aggregates](typed-aggregates.md). The bundled low-level library continues to use integer handles. Every string-literal evaluation allocates a new buffer; free owned handles explicitly. Runtime calls and string allocation are effectful and cannot be discarded by optimization merely because the result is unused.
