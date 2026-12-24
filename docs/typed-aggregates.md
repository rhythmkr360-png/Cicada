# First-class typed arrays and flat records

The reference frontend now has typed aggregate references, including function parameters, return values, inferred/explicit local declarations and assignments. This is a language feature, not an abbreviation for an untyped integer accepted by the checker. The existing checked byte buffer ABI remains available for lower-level code.

| Type | Example constructor | Meaning |
|---|---|---|
| I | `I(100)` | 100 zero-initialized i64 elements |
| D | `D(100)` | 100 zero-initialized binary64 elements |
| B | `B(100)` | 100 false boolean elements |
| r(idd) | `r(idd)(5,2.0,3.0)` | A flat record: integer, double, double |

The three array types have a fixed length chosen at allocation. A record has 1–64 scalar fields, in order; the literal field schema is the structural type. Records with identical ordered field types are interchangeable; records of the same byte size but different field types are **not**. No aggregate implicitly converts to or from a number, even if the underlying implementation uses a handle.

```nr
@1(D)d{
 $1:=0;$2:=0.0;
 ~$1<l($0){$2=$2+$0[$1];$1=$1+1;}
 ^$2;
}
@2(d)d=$0*2.0
@0()i{
 $0:D=D(3);
 $0[0]=@2(1.5);$0[1]=2.5;
 !@1($0);                   # 5.5
 $1:=r(idd)(7,3.5,1.25);
 $1[2]=4.0;!$1[0];!$1[2];  # 7, 4
 f($1);f($0);^0;
}
```

- `a[j]` reads a zero-based element. Array indices must be i64. Record indices must be nonnegative in-range **integer literals**, so field type is known at compile time.
- `$slot[j]=value;` writes the specified element of a local or parameter reference. The value must have exactly the element/field type. Reads can also use a returned reference, e.g. `@1()[0]`.
- `l(a)` gives element or field count as i64. It checks the live handle even for a statically shaped record.
- `f(a)` explicitly releases the storage and returns i64 zero.
- All constructor arguments and index expressions are evaluated once, left to right. Record initializer expressions are evaluated before the record allocation. A store evaluates the reference, index and value before the bounds-checked write.

Array and record references are **not value copies**. Assigning or passing a reference shares its data. Every constructor allocates distinct storage, and freeing through one alias invalidates all aliases. Manual release is required exactly once; overwriting a reference does not release its old allocation. A freed-alias read, write, length or second release traps at runtime. There is currently no lifetime analysis, automatic destruction, nested aggregate, immutable borrowing, typed resize, field names, nullable reference, aggregate equality, generic array-of-record type, or GC.

## Representation, safety and target limits

The frontend checks array elements, record schemas and all calls before compilation. It rejects casts to/from aggregate references, arithmetic or comparison on them, raw xN arguments receiving them, and printing the reference as a number. After checking, a separate lowering pass translates aggregate operations to ordinary checked native buffer operations and small scalar helper functions with collision-free private IDs. Both direct native and optional C backends consume this checked scalar IR.

Each element or field currently occupies eight bytes (including booleans, represented as 0/1). A runtime count check happens **before multiplying by eight** during allocation; array indexing guards the i64 index before multiplying. Existing checked byte accesses then validate live handle and the actual eight-byte access extent. Allocation limits remain 64 MiB per buffer (8,388,608 typed cells) and 65,536 successful allocations per process. Aggregate storage still uses the **same** handle table as the legacy low-level xN operations; a program using raw integer handles can intentionally guess a backing handle and access or corrupt its contents. The feature is static type checking and checked access for ordinary typed code, **not isolation from raw operations**, Rust ownership or a sandbox.

Current supported native target: normal Linux x86-64 (checked native memory runtime), plus the reference C backend. Direct Windows/freestanding memory programs remain unsupported; the existing x21/x22/x23 scalar worker and GPU kernel subsets reject aggregate references/effects. The native self-hosted stage1 frontend does **not** understand this added syntax or wire encoding. No automatic GPU execution or speedup is inferred from these types. Existing optimizer rules may inline the scalar helpers but are not extended to recognize every new typed-array loop.

The semantics above are the default manual mode. Use [checked ownership](checked-ownership.md) for an opt-in static check of owner moves, parameter borrows and balanced releases. Its closed subset deliberately excludes raw integer-handle operations.

## Actual adoption and reproducibility

[examples/typed-particles.nr](../examples/typed-particles.nr) illustrates a semi-implicit Euler simulation using two double arrays (height and velocity), plus a typed config record for steps, dt, gravity and ground clamping. It passes references through several functions, returns a new array, reads/writes both array and record fields and releases all live allocations. Its fixed five-particle case is compared to [legacy raw-offset code](../benchmarks/typed-aggregates/raw-particles.nr) and independent arithmetic. In the exact fixed case, all 11 reported values matched. Canonical source shrank from **571 to 427 bytes** (25.2% less), packed AST from **406 to 301 bytes** (25.9% less), and both native images were 12,888 bytes. The legacy example relies on manual layout/offset preconditions; the new typed example performs checked addressing. These are source/storage sizes, not tokenizer results or performance claims.

```sh
python3 niral.py run examples/typed-particles.nr
python3 niral.py pack examples/typed-particles.nr -o /tmp/particles.nb
python3 niral.py run /tmp/particles.nb
python3 niral.py index /tmp/particles.nb --tiny
python3 niral.py inspect /tmp/particles.nb 1 --tiny
python3 niral.py edit-context /tmp/particles.nb 1 --tiny --runnable
python3 benchmarks/typed-aggregates/verify.py --baseline ../niral-c78116e --output /tmp/verification.json
```

The [wire extension](binary-format.md) retains original scalar signatures and encodings. Typed signatures, source and digests survive pack/unpack, inspect, index, library composition, targeted edit context and checked stable-ID patching; failed type-incompatible patches leave the input unchanged. The [verification receipt](../benchmarks/typed-aggregates/verification.json) records 46 unchanged earlier native executables and packed ASTs, 16 unchanged opt-in eight-worker images, both unchanged and revalidated SPIR-V shaders, and the byte-identical native stage1 bootstrap. The full native/reference suite passed **340/340 tests with no skips** (Khronos Vulkan validation enabled). New tests cover mixed/64-field records, all native optimization levels and C, negative typing/wire cases, index/count overflow, stale aliases, actual side-effect order and ongoing tooling.

This is a foundation for clearer AI-editable programs, not a measured claim about LLM token counts, compile latency, inference throughput or memory-safety equivalence to mature languages.
