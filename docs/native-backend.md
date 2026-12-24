# Direct native backend, Niral compiler v0.6

## Pipeline

.nr symbolic text or .nb packed AST -> static semantic checks -> x64 instruction selection -> byte encoding / branch fixups -> executable image writer -> native CPU execution.

Both source forms go through the same checker. Existing source and binary programs remain compatible; v0.4 added the square-root intrinsic and v0.6 appends runtime-call and UTF-8 literal nodes without altering existing encodings. The direct backend never invokes gcc, clang, an assembler or a linker. native_x64.py implements its own small machine-code emitter and executable image writers using only Python's standard library. The previous C backend remains optional for portability and differential validation.

For example, integer addition is encoded using the x86-64 ADD instruction, integer multiplication with IMUL, branching with relative Jcc/JMP, calls with relative CALL, and floats with SSE2 instructions. This code is not an interpreter: the processor executes the emitted instructions.

## Machine details

- At -O0/-O1/-Os, the legacy private ABI returns raw bits in RAX and passes arguments through R10-addressed stack slots. At -O2/-O3, i64/bool results use RAX and f64 results use XMM0; the first six integers and eight doubles use CPU registers, with overflow arguments through R10-addressed slots. XMM8–15 preserve the scalar local values across internal calls. Constants use RIP-relative pools. Evaluation is left-to-right and boolean operators short-circuit.
- Stack frames are 16-byte aligned before calls; temporary slots preserve values across calls. Integer arithmetic wraps. IDIV traps are guarded. FP comparisons handle unordered NaN. CVTTSD2SI conversion rejects out-of-range values except exact signed-min.
- At -O2/-O3, up to five preserved CPU registers hold frequently used locals and invariant constants. The optimizer applies tree simplification, local scheduling, compare-and-branch fusion, signed reciprocal division and sound integer-range reductions. -O3 also enables small function inlining, counted-loop unrolling and two-lane SSE2 vectorization for eligible loops. See optimizer.md.
- Internal calls do not expose the private ABI to other software. External formatted output calls are made with architecture/OS-specific calling conventions; v0.5 explicitly preserves XMM locals across external calls that the host ABI permits to clobber them.

## Linux executable

The generator writes ELF64 program headers, two loadable segments (RX and RW), non-executable stack metadata and dynamic import tables. The OS dynamic loader resolves **libc.so.6** functions. `__libc_start_main` initializes the runtime, `printf`/`puts` implement formatted printing, and `exit` flushes output and terminates after traps. This uses a standard runtime library but compiles every Niral function directly to machine code. Tested on Linux x86-64 glibc. The dynamic loader path is currently /lib64/ld-linux-x86-64.so.2.

Linux `--freestanding` removes the interpreter, dynamic section and all external imports. The static executable starts directly in generated code, computing with CPU instructions and terminating using the Linux exit syscall; error messages use the write syscall. Only no-print build inputs are accepted; test runner uses output and requires the normal mode.

## Windows executable (experimental)

Directly writes PE32+ executable headers, RX and RW sections, import tables, IAT and console subsystem. It uses the Microsoft x64 ABI for runtime calls (including shadow space and duplicated variadic float arguments) and imports msvcrt.dll and, for traps, kernel32.dll. It is a normal unsigned x86-64 console executable. It does not require GCC or Python at runtime.

Windows PE headers, entrypoint, section permissions and imports were inspected using file/objdump. **No Windows runner was available, so actual execution is unverified.** Windows currently uses a preferred fixed image base (no ASLR relocations) and lacks unwind/debug info; it limits stack-frame allocations to 4080 bytes pending stack probing. Only use the prototype for trusted educational programs.

## Verification and limitations

- Linux native output tested with empty PATH and deliberately invalid CC, proving that no external compiler or assembler is necessary.
- Freestanding example executed and returned status 42, with no dynamic library.
- 58 regression/differential test methods on Linux, including optimizer-specific checks; see test-results-v06.txt. Windows header verification only.
- Three historical microbenchmarks show substantial improvements over v0.2. Niral surpassed optimized C on the bounded modular recurrence and was close on the other two cases. These microbenchmarks do not establish general-purpose performance. See benchmark-suite-v03.json and the v0.4 and v0.5 benchmark manifests. The 3D benchmark still trails GCC -O3.
- The full compiler remains a Python program; v0.6 has a Niral-written stage-0 subset compiler and checked heap buffers, file operations and library array/record accessors. Full self-hosting, first-class records, ownership, namespaces, concurrency and FFI remain future work.
- No sandbox: untrusted code can consume resources; loops can be infinite, recursive calls can exhaust the stack. Fixed mapping, missing full hardening and no formal proof of correctness mean this is not a production security-critical compiler.

## v0.6 Linux runtime

The handwritten emitter in runtime_x64.py generates direct x64 routines for memory and files; libc allocation and file operations are linked dynamically. Native byte and field reads/writes use checked addresses and CPU instructions. The buffer table is loader-zeroed writable virtual memory with no file-sized 1 MiB table. The scalar-only code path remains unchanged. Programs using the new runtime are rejected for direct freestanding or Windows targets. See [runtime](runtime-v06.md) and [bootstrap verification](bootstrap-v06.md).

## Native self-hosted compiler (v0.7)

See [self-host-v07.md](self-host-v07.md) for the separate Niral-written frontend and scalar emitter, runtime seed ABI 2, reproducible self-build and full-scene results. This document describes the optimizing reference backend.
