# Direct checked binary64 memory operations

A binary64 buffer read returns the exact stored IEEE bits. Previously, the
native scalar emitter often loaded those bits into a general-purpose register
then copied them to XMM. A floating store did the inverse and could also
stage the byte offset in a temporary stack slot.

Star Thought now emits scalar **MOVSD memory loads and stores** at suitable
checked `x16` and `x17` sites. The change applies to existing programs on
hosted serial Linux x86-64 native `-O3`; no new source, packed opcode, raw
pointer access, type or ABI is introduced.

## Safety and eligibility

The handle must be a scalar local, the offset a pure register-schedulable
wrapping i64 expression, and a store value an existing safe scalar SSE
expression. The offset is still evaluated before the value. The integer
offset stays in RSI while a store value is evaluated in XMM; a value already
in a local floating register can be stored directly. No accepted value
expression touches RSI: floating arithmetic and local/literal loads use XMM
or compiler frame slots, while exact induction tables use R10/R11.

After the arguments, the **original** checks execute:

- No descriptor: validate the live handle and complete eight-byte access.
- Lazy descriptor: perform its existing first-access validation and cache
  the current pointer/length; check the complete word on every access.
- Eager descriptor: use the existing exclusive word-start limit and cold
  path that distinguishes invalid handles from out-of-bounds access.

Only then does MOVSD copy all 64 bits. It is a data transfer, not arithmetic,
so it neither quiets a signaling NaN nor changes signed-zero/subnormal bits.
Stores still return zero. Aliases observe every write at its original
position; no value or content is cached. A trap in the computed floating
value still occurs before an invalid handle or bounds error just as before.
No FP operations are reassociated, speculated, fused or simplified.

Effectful offsets/values, unproved conversions, calls, and existing
register-based proved span / fixed-region paths retain their previous
lowering. Windows, Wasm, C, GPU kernels and programs with an actually admitted
parallel record driver or an explicit parallel map keep their existing
emitters. An inactive worker-count request retains the same direct memory
lowering as a serial build.

Compare code generation using:

```sh
python3 cicada.py build input.cicada -O3 --no-direct-fp-memory -o previous
python3 cicada.py opt-report input.cicada -O3
```

## Matched measurements

The [benchmark receipt](../benchmarks/direct-fp-memory/verification.json)
records every sample, compiler/input/output hashes and C++ flags. The two
memory workloads include eight full passes, startup, file reading,
allocation and the checksum. The renderer includes a full 64,000-pixel
checksum. Output-file writing and pixel printing are not timed. Four
warm-up rounds precede 40 randomized paired rounds on each pinned logical
CPU. All times are whole-process milliseconds.

| Workload | CPU | Public parent | Direct XMM | C++ O3 |
|---|---:|---:|---:|---:|
| 2D softened central-force particle step, 131,072 records | 5 | 18.76 | 17.50 | 13.03 |
| same | 8 | 19.83 | 18.17 | 13.69 |
| 2D binary64 image diffusion, 228,404 interior pixels | 5 | 13.63 | 12.97 | 5.98 |
| same | 8 | 14.48 | 13.69 | 6.26 |
| Reflective white-room renderer | 5 | 23.96 | 23.80 | 22.23 |
| same | 8 | 24.79 | 24.66 | 23.00 |

The independent particle simulation gained approximately **9–10% paired
throughput** (71/80 rounds faster). Image diffusion gained approximately
**5%** (69/80 rounds faster). The renderer was neutral within measurement
noise and is included as a 3D compatibility control, not a rendering
speedup claim. The C++ implementations are still faster. No general
performance or token-cost advantage is inferred.

Every output matched bit-for-bit: 524,288 binary64 particle fields and
228,404 diffusion pixels against independent Python oracles and optimized
C++; all 64,000 rendered RGB pixels against the previously verified C++
reference. The pinned parent, switch-off, new compiler, packed input, native
O0 and C backend agreed. Switch-off executables matched the public parent
byte-for-byte; source and packed produced the same new native image.
Integer telemetry, chroma and exposure controls were unchanged.

The receipt's machine was a Xeon Platinum 8573C. Reproduce with Python 3.12+,
Pillow, g++, and the exact parent checkout
`5e73a95d1cd6dbafd71b54f898a2ccfb812096c0`:

```sh
python3 -m unittest discover -s tests -p test_direct_fp_memory.py
python3 benchmarks/direct-fp-memory/verify.py --baseline /path/to/parent \
  --cpu 5 --cpu 8 --runs 40 --output /tmp/direct-fp-memory.json
```

Use CPU numbers allowed on your machine, or omit both CPU options for
correctness validation only.
