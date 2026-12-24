# Native bootstrap milestone — Niral v0.6

The project now contains its first compiler implemented in **Niral source**, [bootstrap/stage0.nr](../bootstrap/stage0.nr).

There are two distinct compilers:

1. The **full v0.6 compiler** is still implemented in Python. It implements the existing scalar language, new runtime, optimizations, Linux and experimental Windows machine images.
2. The **stage-0 compiler** is implemented entirely in Niral. Build it once with the full compiler to obtain a native Linux x86-64 executable. It then compiles a deliberately small Niral subset from either symbolic text or packed AST, generating freestanding ELF64 machine instructions without launching Python, another compiler, an assembler, or a linker.

## Test it

```sh
python3 niral.py build bootstrap/stage0.nr -O 2 -o niral-stage0
printf '@0()i=(8+6)*3\n' > answer.nr
./niral-stage0 answer.nr answer
./answer
echo $?
```

Result: exit status **42**. Stage0 creates a new owner-executable output file, refuses to replace an existing path, and gives diagnostics for unsupported or malformed input. It needs normal Linux/glibc to execute. The generated child is a freestanding Linux ELF with an RX load segment and a non-executable stack; no Python or libc in the child.

Verify text and packed compilation together:

```sh
python3 bootstrap/verify_stage0.py
python3 -m unittest discover -s tests -v
```

Actual verified results:

| Item | Result |
|---|---:|
| Stage-0 native compiler at -O2 | 17,712 bytes |
| Generated freestanding executable | 245 bytes |
| Symbolic example | 14 bytes including newline |
| Packed equivalent | 12 bytes |
| Text and packed compiled output | byte-for-byte identical |
| Exit status | 42 |
| Tests | 58/58 |

The stage-0 compiler was executed with an empty PATH, deliberately invalid PYTHONHOME, and invalid CC. It produced the executable directly. The verification script itself is Python, but neither stage-0 compilation nor its generated program uses Python. The raw report is [stage0-verification-v06.json](stage0-verification-v06.json). The original and hardware-sqrt 3D workloads also produced byte-for-byte identical Linux executables in full v0.5/v0.6 compilation, verifying no change in their old native code; no new performance timing was performed.

## Supported stage-0 subset

One function `@0()i=expression` or `@0()i{^expression;}`: signed i64 values (packed form includes the minimum signed i64), decimal nonnegative literals with unary minus in text, parentheses, wrapping addition/subtraction/multiplication, whitespace, comments, optional trailing semicolon. The packed form accepts the corresponding existing integer opcodes. Strict input cap 64 KiB and expression nesting cap 200. The minimum signed i64 cannot be written as a single decimal negative literal in stage-0 text; use packed input or an equivalent expression. The result is a process exit status, with out-of-range values exiting 70. It does not print or implement all operators/functions.

Stage0 emits machine code for each expression, not a precomputed answer. Tests compare symbolic and binary input for multiple expressions and reject invalid/trailing/unsupported source. It cannot compile arbitrary Niral programs, and it cannot compile its own source.

## Next steps toward full self-hosting

- Grow the Niral-written compiler: general tokenization, parsing, typed AST/records, slot scopes and validation, function signatures and calls, branches/loops, full packed reader and writer.
- Implement the runtime operation lowering and full executable writer in Niral, so stage1 can compile source using memory and files (including the compiler itself).
- Compile stage1 with the existing full compiler. Use the resulting stage1 to compile its own source, and repeat to verify functional or reproducible output.
- Port optimized code generation and the remaining optimizer passes. Keep the Python compiler as a reference and compare the two on diverse tests and actual workloads.
- Only after the full Niral-written compiler can build itself and supported applications should Python be removed as a requirement for normal compilation.

This is a working bootstrap foundation, **not completed self-hosting**.
