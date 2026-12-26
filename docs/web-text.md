# Checked text in Cicada: bytes in, numbers or bytes out

The same [text package](../packages/text/text.cicada) works with native
checked code and with borrowed browser arrays. It can read exact decimal
records, validate UTF-8, walk lines and copy byte ranges. It is ordinary
Cicada: no JS parser, app-specific opcode, implicit file access, Unicode
normalization or new string type.

## Two applications

[Frame Budget](web-ui-buffers.md#frame-budget-local-frame-time-trace-analyzer)
parses a whole timing file with one call:

```text
:use text;
# raw: file bytes; us: caller-owned output, one integer per frame
n:=text.fixedLines(raw,us,3,1,1000000,32768);
```

Decimals here are milliseconds, with three places of precision. `16.667`
therefore becomes exactly 16,667 microseconds. Negative returns are errors,
not frame counts. The UI discards any partially written prefix on error.

The independent [outline reader](../packages/apps/text-inspect.cicada)
performs no numeric parsing. `longestLine(bytes)` reports the longest line's
Unicode scalar count (zero for no content; −1 for invalid UTF-8).
`plainOutline(bytes,out)` removes **one** heading (`# `…`###### `) or quote
(`> `) prefix at the start of each line, drops a single initial BOM and
normalizes CR, LF and CRLF to LF. Other bytes, interior BOMs, punctuation,
empty lines and final newlines are preserved. It is not a Markdown parser.

For example, a UTF-8 input with leading BOM and Windows line endings:

```text
# Title

> 字 — ₹50 🐍 é
Room #7, 2 * 3.
Last line
```

produces `Title\n\n字 — ₹50 🐍 é\nRoom #7, 2 * 3.\nLast line`. The accent
remains a separate combining scalar; nothing converts it to precomposed
`é`. `plainOutline` returns the output byte count, −1 for malformed UTF-8,
or −2 if the result won't fit. It checks the entire input and output size
before modifying the destination; bytes past the returned length stay as
they were. The native and Wasm tests compare the actual output bytes, not
just the length.

The same outline functions now accept an explicit logical byte count in
`longestSpan(bytes,n)` and `outlineSpan(bytes,n,out)`; the original
whole-buffer functions call them with `n=l(bytes)`. See the real
[Plain Outline editor and live UTF-8 UI guide](web-ui-text.md) for using
those functions with fixed-capacity borrowed arrays.

## Build and use

```sh
python3 cicada.py wasm packages/text-inspect.nproj --web-compact \
  --export longestLine --web-layout longestLine=u8 \
  --export plainOutline --web-layout plainOutline=u8,u8 -o /tmp/outline.wasm
```

Use [the compact array host](web-compact.md) to allocate a u8 input from
`new TextEncoder().encode(yourString)` or original file bytes and a
**separate** u8 output with capacity `input.length` for this application.
Run `plainOutline` via `host.run`; on a nonnegative result, read only that
many bytes from the output copy. No raw address, JS string, file handle or
DOM reference crosses into the Cicada application. Native callers use
ordinary `I` arrays with byte values; see the
[native/Wasm regressions](../tests/test_web_text.py) for executable examples.

Add the package to your own project as an [exact local pin](local-packages.md)
and write `:use text;` in the module that needs it. Wasm projects use
the same deterministic, local-only package linker as native projects and
require explicit exports from the application root. All linked declarations
and bodies are checked against the requested Wasm target first; only reachable
code is emitted. Unused code is not a way to hide unsupported instructions.
Use `cicada lock <project>.nproj --target wasm` after *reviewing* a changed
Wasm-target dependency; by itself a lock does not enable any host imports or
update as part of a build.

## API and error contracts

All indexes are signed 64-bit **byte offsets**; spans are half-open
`[lo,hi)`. Valid bounds are `0 <= lo <= hi <= l(a)`. Every output has a
fixed capacity in elements. Prefer u8 source and byte destination storage on
the web; a native or wide input must contain integers in 0…255 to represent
bytes. These are scalar numbers or byte arrays, not NUL-terminated strings.

| In module `text` | What it returns |
|---|---|
| `afterBom(a)` | 3 only for an initial `EF BB BF`, otherwise 0. No other bytes are interpreted or validated. |
| `lineEnd(a,lo,hi)` | First CR/LF offset, or `hi`; −1 for invalid bounds or a nonbyte inspected before the separator. Does not validate UTF-8. |
| `nextLine(a,pos,hi)` | Offset after CRLF, CR or LF; `hi` at end. −1 for invalid bounds or a position not at a separator/end. Does not scan the remainder. |
| `scalar(a,pos,hi)` | The Unicode scalar beginning at `pos`, or −1 for bad bounds, no scalar or an invalid encoding there. NUL is valid and returns 0. |
| `scalars(a,lo,hi)` | Count of complete, valid Unicode scalar values (0 for an empty span), otherwise −1. Rejects truncated/overlong encodings, bad continuations, surrogates and values above U+10FFFF. Does not strip BOMs. |
| `fixed(a,lo,hi,places)` | One exact nonnegative i64 scaled by `10^places`, or −1. Places must be 0…18. At least one ASCII integer digit, optionally a point and 1…places ASCII digits. Only space/tab may surround the field. No sign, exponent, Unicode digits, rounding, NaN or wraparound. |
| `fixedLines(a,out,places,min,max,limit)` | Counts parsed records, skipping blank lines and one initial BOM. Includes values in `[min,max]`, with `0 <= min <= max`; limit must be nonnegative. −1 for bad configuration/line/value; −2 if the next valid record exceeds `limit` or the output length. Complete earlier records remain written; the failing record and remaining suffix are untouched. Empty input returns 0. |
| `copy(a,lo,hi,out,at)` | Number of bytes copied; −1 for bad bounds/offset or a nonbyte in the copied span; −2 for insufficient output capacity. The capacity check precedes the byte scan. A failure never partially writes. No UTF-8 validation; arbitrary bytes are valid. |

`copy`, `fixedLines` and `plainOutline` require **distinct, nonoverlapping
input and output arrays**. This is not an in-place move operation, even
for disjoint ranges of the same array. Checked Cicada rejects passing the
same array to a reader and writer at compile time. The compact Wasm export
also rejects overlapping borrowed buffers before modifying them; the
[JS tests](../tests/text_bytes_check.mjs) check that the original buffer
stays unchanged. Manual/unchecked callers must honor the same precondition.
For `fixedLines`, the chosen destination storage must represent every
accepted result: u32 works for frame microseconds, but use i64 to preserve
the full signed range. Narrow writes trap under the existing array ABI;
they do not truncate or return a different numeric value.

This package does not provide locale-aware number formatting, grapheme
counting, normalization, casing or arbitrary DOM string output. A scalar
count is not a count of user-perceived characters. The numeric parser is
deliberately ASCII-only; the outline reader validates complete UTF-8.
