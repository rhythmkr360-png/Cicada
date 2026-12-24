# Niral v0.6 memory, buffers, records and files

Niral now has enough low-level runtime operations to implement a small compiler in Niral itself. The **direct native** implementation is Linux x86-64 with glibc; generated instructions call the native runtime directly, and never invoke Python, C compilation or a VM. The optional C backend provides a matching reference for x0–x20.

## Compact system operations

`xN(...)` is a runtime operation, not an ordinary function ID. Numeric IDs and argument signatures below are stable. Results and arguments are i64 unless marked d (binary64). A discarded result can use a statement such as `x4($0);`.

| Form | Result / behavior |
|---|---|
| x0(n) | Allocate a zeroed n-byte buffer; return handle |
| x1(h) | Length in bytes |
| x2(h, offset) | Read unsigned byte, 0–255 |
| x3(h, offset, value) | Store byte, return value |
| x4(h) | Release buffer, return 0 |
| x5(path) | Read entire seekable file, return new buffer |
| x6(path, h) | Write/truncate file, return bytes written |
| x7(h, offset) | Read little-endian signed i64 |
| x8(h, offset, value) | Write little-endian i64; return value |
| x9(dst, di, src, si, n) | Copy n bytes, overlap allowed; return n |
| x10() | Argument count, including executable name |
| x11(index) | New byte buffer with argument bytes |
| x12(h) | Write bytes to stdout, return length |
| x13(h, n) | Resize existing handle, preserving prefix and zeroing new bytes; return h |
| x14(status) | Exit process with status 0–255; never returns |
| x15(h) | Write bytes to stderr, return length |
| x16(h, offset) | Read little-endian IEEE binary64 (d) |
| x17(h, offset, value:d) | Write little-endian binary64; return 0 |
| x18(path, h) | Exclusively create a new executable (owner mode 0700); return bytes written |
| x19(path, h) | Exclusively create a new regular file; return bytes written |
| x20(h) | v0.7: parse finite binary64 with the C-locale conversion, returning its exact signed i64 bit representation |
| x21(kernelID, out, count, seed, workers) | [Native scoped parallel map](native-parallel-map.md), Linux x86-64/glibc ≥2.34 only. Calls a pure integer worker per index, writes disjoint eight-byte cells and returns count after all work finishes; multiple parallel calls can reuse a [worker pool](native-worker-pool.md). |
| x22(kernelID, input, out, count, seed, workers) | [Checked immutable-input i64 map](parallel-input-map.md), same native target/pool as x21. Maps each (index, value, seed) to a disjoint output word; input and output handles must be distinct. |
| x23(k,input,output,count,seed,workers) | [Parallel compact u32 map](compact-input-map.md): distinct checked buffers, four-byte little-endian cells, zero-extended input and low 32 result bits, returns count. Linux x64/glibc 2.34+ only. |

All offsets are zero-based byte offsets. Unaligned integer and real fields are allowed. Out-of-bounds, negative sizes, invalid or freed handles, byte values outside 0–255, bad argument indexes and I/O failures trap with status 70. File paths are byte buffers with no embedded NUL; the runtime adds a hidden terminating zero. Files written with x6 may be overwritten. x18 and x19 never open an existing path for replacement. Failed writes can leave a partial file; these interfaces do not claim atomic writes or sandboxing.

A double-quoted string literal uses JSON escaping and allocates a new UTF-8 byte buffer on each evaluation, including embedded zero bytes when requested. For example:

```nr
@0()i{$0:="Niral";!x1($0);x12($0);x4($0);^0;}
```

This prints length 5, then the raw bytes Niral. No implicit newline is appended by x12/x15. UTF-8 is stored as bytes; lengths, offsets and slices are byte-based, not Unicode character-based.

## Low-level array and record layouts

For new code, the reference frontend also supports [first-class typed aggregate references](typed-aggregates.md). Their types cannot implicitly become numeric handles; this section documents the still-supported legacy raw-buffer library.

The bundled [stdlib/buffers.nr](../stdlib/buffers.nr) uses numeric IDs 1000–1012 and 1099. A field uses eight bytes. Integer and double accessors validate element indexes, then call the checked native byte runtime.

| ID | Signature | Meaning |
|---|---|---|
| @1000 | (i)i | Allocate n eight-byte fields |
| @1001 | (i)i | Field count (requires byte length multiple of 8) |
| @1002 | (ii)i | Integer field read by index |
| @1003 | (iii)i | Integer field write |
| @1004 | (ii)i | Resize field array |
| @1005 | (ii)b | Byte-for-byte string/buffer equality |
| @1006 | (ii)i | Concatenate two buffers into a new buffer |
| @1007 | (iii)i | New byte slice (handle, start, count) |
| @1008 | (i)i | Allocate record fields |
| @1009 | (ii)i | Read integer record field |
| @1010 | (iii)i | Write integer record field |
| @1011 | (ii)d | Read floating field |
| @1012 | (iid)i | Write floating field |
| @1099 | (i)i | Diagnostic and trap (does not return) |

Example record: three fields, respectively integer ID, double coordinate and string handle:

```nr
@0()i{$0:=@1008(3);$1:="Niral";@1010($0,0,12);@1012($0,1,3.5);@1010($0,2,$1);!@1009($0,0);!@1011($0,1);x12(@1009($0,2));x4($1);x4($0);^0;}
```

Run using:

```sh
python3 niral.py run examples/memory.nr --lib stdlib/buffers.nr
python3 niral.py pack examples/memory.nr --lib stdlib/buffers.nr -o memory.nb
python3 niral.py run memory.nb
```

Repeat `--lib` to merge additional source or packed definition files into a single program before checking. Function IDs must be globally unique. The combined packed file is self-contained; a build embeds reachable code. This is explicit composition, not a module namespace or package manager. The single-file patch command does not accept libraries.

Pass process arguments with repeated `--arg` flags when using `run`, or pass normal arguments to a built native executable.

## Memory model and limitations

- Buffers are heap allocations with explicitly owned integer handles. Handles are checked against an internal table, not treated as hardware addresses. One handle is never reused during a process, so a stale released ID traps.
- Maximum 64 MiB per buffer and 65,536 successful allocations per process; resizing preserves the handle. The 1 MiB handle table occupies loader-zeroed virtual memory (not an extra MiB in the executable file). Buffers have one inaccessible zero byte after the visible length.
- This is a manually managed low-level representation. Integer-backed handle IDs are not statically distinguished from numbers, and callers must follow record field layouts and release each allocated buffer. The raw integer-handle runtime has no garbage collector or ownership checker. There are no general references, named/nested types or Unicode codepoint indexing yet. First-class scalar-array and flat record references are available in the newer reference frontend, but raw integer operations still share the same handle table and can access their backing allocations by guessed IDs. That is why the [opt-in ownership checker for typed aggregates](checked-ownership.md) rejects raw handle operations throughout a checked program.
- All existing scalar programs retain their original AST encoding and machine code. 31 and 32 are additive binary-AST opcodes for runtime call and UTF-8 literal; older readers reject them.
- Scalar-only builds retain the existing Windows and freestanding Linux capabilities. Programs using any memory/file operation or string literal are rejected for direct Windows or freestanding builds. Native runtime calls use libc on normal Linux builds; x18 is POSIX-specific in the C reference.
- User programs can access files with the permissions of the running process, consume resources and exit. Run only trusted code; this is not an untrusted-code sandbox.

x20 rejects an empty conversion, trailing characters, embedded NUL, and nonfinite results; it traps with status 70. The default C locale is used. Decimal underflow may round to zero.

See [bootstrap verification](bootstrap-v06.md) for the native Niral-written stage-0 compiler.
