# Compact browser arrays (v2)

Cicada's original [borrowed-array ABI](web-arrays.md) stores every I, D and B
element in eight bytes. The optional `--web-compact` target can use one or
four bytes instead, while preserving the existing source-level types.
It is an **additional target ABI**, not a change to the native language or
to the v1 descriptor format. Existing v1 programs and the original orbital
animation retain their exact Wasm bytes. This feature remains opt-in.

## Storage choices

| Cicada type | Storage | Bytes/element | JavaScript transfer array |
|---|---|---:|---|
| I | `i64` (default) | 8 | BigInt64Array |
| I | `u8` | 1 | Uint8Array |
| I | `u32` | 4 | Uint32Array |
| D | `f64` | 8 | Float64Array |
| B | `bool` | 1 | Uint8Array of 0 or 1 |

Cicada's arithmetic is still signed i64 / binary64 / boolean. A read from
unsigned storage is zero-extended to i64. A write that cannot fit into
the chosen unsigned storage **traps**: negative values, 256 in `u8`, and
4,294,967,296 in `u32` are not silently truncated. Prior successful writes
are not rolled back. Use i64 (or v1) when all signed values must be representable.
For a program whose values fit, its ordinary native I array and browser
compact I array give the same values. Choosing a narrow buffer is a new
explicit constraint, not an unconditional equivalence for arbitrary programs.

For an ordinary browser pass with resident inputs, output arrays and trailing
scalars, see the [optional high-level buffer bindings](web-buffer-pass.md).
Use the lower-level API below for other signatures or direct control of loans.

## Reusable API and optional layout specialization

```text
:names
@1:boost(v:I){
 for j in l(v){v[j]=v[j]+1;}
 ^l(v);
}
```

```sh
python3 cicada.py wasm gain.cicada --web-compact --export boost -o gain.wasm
```

In the browser:

```js
import {openCompactArrays} from "./cicada-compact.mjs";
const app = await openCompactArrays("./gain.wasm");
const values = app.allocate("I", 3, "u8");
try {
  values.write(Uint8Array.of(10, 20, 30));
  console.log(app.run("boost", values));                // 3n
  console.log(values.readInto(new Uint8Array(3)));       // [11, 21, 31]
  console.log(values.byteLength);                       // 3
} finally {
  values.close();
}
```

The same compiled function accepts a u32 or i64 buffer of type I. Choose the
representation per allocation. The v2 bridge implements bounded reusable
memory and fresh views on each transfer, so growth does not invalidate
the buffer object. It checks ordinary argument types, cross-instance use,
released or unknown buffers, exact transfer lengths and reentry during a
synchronous call. No permanent linear-memory views escape it.
`reservedBytes` reports current linear memory size, including page
rounding and retained reusable space; `byteLength` reports logical payload,
not eight-byte allocator padding or browser-engine overhead.

If the representation is always known, declare an explicit layout at a
selected export:

```sh
python3 cicada.py wasm gain.cicada --web-compact --export boost \
    --web-layout boost=u8 -o gain.wasm
```

Repeat `--web-layout` for other exports. The comma-separated storage names
follow only array parameters, in declaration order (skip scalar arguments).
For example, `grade=u8,u8,u32` describes the photo demo's input pixels,
output pixels and histogram. Use the actual export name (e.g. `f2` for a
packed input with numeric aliases). Wrong choices are rejected at compilation,
and the bridge plus the module entry both check the required storage.
A direct internal call into a contracted export must obey its contract as
well. Detectably incompatible call graphs are rejected instead of relying
on the host to notice.

The compiler propagates possible layouts through checked internal calls,
including recursive cycles. A uniquely known stride enables direct
width-specific Wasm loads/stores; mixed callers retain checked tag
dispatch. It caches validated descriptor bases and lengths in private
function locals. A direct u8 or u32 load cast to f64 can use the exact
unsigned i32-to-f64 conversion, without going through i64. It still evaluates
index/RHS expressions exactly once in language order, checks the complete
i64 index before wrapping to wasm32, and tests representability before a
narrow store. No arithmetic is approximated.

## Trusted-host binary contract

v2 uses tagged i64 spans: the low 32 bits are a byte offset, the next
30 bits are the element count, and the top two bits encode log2(stride).
Tag 0 = one byte, 2 = four bytes, 3 = eight; tag 1 is reserved. D requires
tag 3, B requires tag 0, I allows 0/2/3. Module entry checks the tag,
appropriate alignment, a 64 MiB payload cap per array (up to 67,108,864
u8/boolean elements), and current linear-memory extent using wide arithmetic.
Overlapping *byte ranges*, even when their element widths differ, trap if
either parameter or a transitive callee can write. Empty and overlapping
read-only ranges are allowed. Ordinary compact array stores cannot access
metadata. Non-shared linear memory starts at 64 KiB, grows lazily to at
most 256 MiB (allocation may fail earlier), and reused allocations are
zero-initialized. The bridge pads allocations to 8-byte boundaries.

The exported memory is `cicada.memory`, and the metadata section is
`cicada.web-arrays.v2` (not compatible with v1). JSON rows describe
`[exportName, parameterTypes, resultType]` or the same followed by a layout
array containing a storage name at each contracted array argument and null
at scalar arguments. A custom JS host with direct access to the raw exported
memory is trusted to track lifetimes, representation, and identity itself;
the tag/extent checks are not a security boundary protecting a module
from the host intentionally editing its own bytes. The bridge does not
accept the wrong version's metadata. Nothing enables native FFI, networking,
threads, owned Wasm arrays, records, or arbitrary JS imports.

## Real photo example: same result, smaller storage

```sh
python3 examples/web-photo-compact/build.py
```

Open [the compact Light Table](../examples/web-photo-compact/standalone.html)
in a real browser. The 1,564-byte compiled module performs exposure/contrast
and builds a 32-bin brightness histogram, in a single call with zero JS
imports. The entire offline page is 18,173 bytes. Both browser demos
share the [same authored UI](../examples/web-photo/index.html) and the
same image algorithm; the compact build regenerates the modular HTML and
its self-contained counterpart with narrow transfers and an integer
pixel/histogram kernel. The v1 demo remains byte-identical. The sample
or a local JPEG, PNG or WebP can be edited; no data is uploaded. As before,
browser file previewers that block scripts cannot execute the demo.

On a 384×240 thumbnail (92,160 pixels), the two RGB buffers plus 32 histogram
bins use **4,423,936 bytes in v1 and 553,088 bytes in v2**, 87.5% less
logical storage (roughly one-eighth); the latter matches byte-oriented JS.
The v1 memory reservation for this allocation is 4,456,448 bytes at minimum
after Wasm page rounding; v2 measured 589,824 bytes. These are pixel/histogram
payload and linear-memory figures, not total browser process RAM.
A full editor still needs image decode/display and transfer buffers.

### Warm desktop-browser timings

One Chromium 156 session, medians of 24 randomized-order rounds with ten
edits per round, after warmup; all outputs compared. Same pixel grading and
histogram, explicit copies included where indicated:

| Implementation | Milliseconds/edit |
|---|---:|
| v1 Wasm, resident arrays | 1.655 |
| v2 dynamic storage, resident arrays | 2.385 |
| v2 fixed-layout Wasm, resident arrays | 2.170 |
| Byte/U32 JavaScript | **1.235** |
| v1 including copy in/out | 1.975 |
| v2 fixed including copy in/out | 2.190 |

Fixed-width specialization is about 9% faster than dynamic v2 in this test,
but **compact storage is not a speed improvement over v1 or optimized JS**.
The primary win of the compact ABI by itself is memory. The subsequent opt-in
[range optimization](web-ranges.md) speeds up these compact kernels and includes
new matched photo, sensor and integer tests. All versions must do the same work; the compiler
still performs checked narrow writes and integer bookkeeping, and the
browser engine has its own optimization behavior. Do not compare these
algorithm-only measurements to device FPS, UI latency or whole-program
performance. The actual panel's fast responsiveness does not establish
a generic speed advantage.

[Browser verification](../benchmarks/web-compact/verify-browser.cjs) ran
the real served and offline pages at desktop and phone-sized touch layouts,
compared every RGB component and histogram bar for the edited sample,
tested keyboard/touch, file loading, before/after and reset, and found no
unexpected network requests. Each sample edit checked 276,480 RGB
components, and the matched warm benchmark compared 13,271,040 components
and 1,536 bins across the compact variants with exact results. Native and
packed/Node Wasm regression checks also cover same-source correctness,
raw cross-width aliasing, extent overflow, fixed/dynamic joins and recursion,
storage errors, release/reuse, reentry, and exact unsigned-to-double casts.
Physical phones, Safari and Firefox are untested.

```sh
python3 -m unittest discover -s tests -p 'test_wasm*.py'
# With local Playwright/Chromium installed:
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-compact/verify-browser.cjs
```

See the [raw browser receipt](../benchmarks/web-compact/verification.json).

The compact handle also supports `readPrefix(count)`: a checked independent
typed snapshot of the logical first `count` elements, up to the allocated
length. It is unavailable while Wasm borrows the buffer or after release, and
never returns a view into linear memory. Existing full `readInto` is unchanged.

## Checked unsigned counter updates (opt-in)

With a fixed u8/u32 layout, `--web-opt-updates` can share one checked address for an in-place constant increment/decrement with an identical local or literal index. Values that do not fit still trap before writing. No image-specific operation or ABI is introduced; unsupported patterns keep their original code. It does not enable `--web-opt-ranges`. See [exact rules, mixed benchmark outcomes and the Signal Room demo](web-photo-scopes.md).
