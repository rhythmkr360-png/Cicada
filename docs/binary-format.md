# Niral Binary AST (.nb), format 1

This is a lossless encoding of the **semantic AST**, not a lossless encoding of comments, whitespace or arbitrary source formatting. It can be parsed without a character lexer and is not a native executable.

## File

| Field | Encoding |
|---|---|
| Magic and version | 4 bytes: 4E 52 4C 01 |
| Function count | ULEB128 |
| Functions | Count records, in source order |

Unsigned values use canonical ULEB128 (least-significant 7 bits first, continuation high bit). Signed i64 literals use ZigZag (n << 1 XOR n >> 63) encoded as unsigned ULEB128. Float constants are 8-byte IEEE binary64 little-endian. The reader rejects truncated fields, invalid opcodes, invalid signatures, trailing data and overlong varints, then applies static checks.

## Function record

1. Stable ID: ULEB128.
2. Signature header: low 2 bits return type; bit 2 test flag; upper 5 bits parameter count, where 31 means an extended count (next ULEB128).
3. Parameter types: four 2-bit codes per byte, low-order first; unused high bits zero.
4. One body AST node; block node means statement body.

Type codes in the original signature: 1=i, 2=b, 3=d. Tests require zero parameters and b return.

### Additive aggregate type signatures

The original header byte layout is unchanged for every scalar-only function signature. A header of exactly zero (invalid in the earlier format-1 reader) is now an escape: canonical ULEB128 parameter count, one extended type for the return, one extended type for each argument, followed by the body. At least one extended type must be aggregate; an all-scalar escaped signature is rejected as noncanonical. Tests still use the original scalar signature form.

Extended type bytes: 1=i, 2=b, 3=d, 4=I, 5=B, 6=D, 7=flat record. A record type byte is followed by canonical ULEB128 field count 1–64, then packed two-bit scalar types (four per byte, same ordering and zero-padding rule as original arguments). No nested types. Declared local types use the same extended type encoding; byte 0 is still inference only in a declaration. Casts accept scalar types only.

## Nodes

Each node starts with a one-byte opcode. Nested AST nodes are recursively encoded. A node-list field is an unsigned count then that many nodes. Fixed-arity nodes require no length prefix.

| Decimal opcode | Node | Payload |
|---:|---|---|
| 1 | int | ZigZag/ULEB128 |
| 2 | float | binary64 LE |
| 3 | bool | byte 0/1 (encoder uses short forms) |
| 4 | var | slot ULEB128 |
| 5 | call | function ID ULEB128, node-list args |
| 6 | cast | type byte, one node |
| 7 | negate | one node |
| 8 | logical NOT | one node |
| 9 | logical OR | two nodes |
| 10 | logical AND | two nodes |
| 11 | equal | two nodes |
| 12 | not equal | two nodes |
| 13 | less | two nodes |
| 14 | less/equal | two nodes |
| 15 | greater | two nodes |
| 16 | greater/equal | two nodes |
| 17 | add | two nodes |
| 18 | subtract | two nodes |
| 19 | multiply | two nodes |
| 20 | divide | two nodes |
| 21 | remainder | two nodes |
| 22 | declaration | slot ULEB128, type byte (0 inferred), initializer node |
| 23 | assignment | slot ULEB128, value node |
| 24 | return | one node |
| 25 | print | one node |
| 26 | if | condition, then block, else block (may be empty) |
| 27 | while | condition, body block |
| 28 | block | node-list statements |
| 29 | discarded call | call or runtime-call node |
| 30 | square root (v0.4) | one node |
| 31 | runtime call (v0.6) | operation ID ULEB128, node-list args |
| 32 | UTF-8 buffer literal (v0.6) | byte length ULEB128, exact UTF-8 bytes |
| 33 | array_new | extended array type, count expression |
| 34 | record_new | extended record type, initializer node-list |
| 35 | element | aggregate-reference expression, index expression |
| 36 | element_set | variable-reference node, index expression, value expression |
| 37 | length | aggregate-reference expression |
| 38 | release | aggregate-reference expression |

### Compact special forms

| Byte range | Meaning |
|---|---|
| 0x40..0x5F | Slot references $0 through $31, no payload |
| 0x60..0x7F | Integer literals -8 through 23, no payload |
| 0x80 | false |
| 0x81 | true |

These compact forms are emitted instead of the more general var/int/bool node + payload. The decoder also accepts their general forms. Unknown opcodes are reserved, not silently skipped. v0.7 reads all earlier format-1 files; x20 is an additive runtime operation ID, not a new AST opcode. v0.3 and older readers reject the additive opcode 30; v0.5 and older readers reject opcodes 31/32. The reference frontend understands additive aggregate opcodes 33–38 and escaped signatures; older readers including native stage1 reject them. Runtime operation IDs are a separate namespace and are checked against the signatures in runtime-v06.md. String bytes must be valid UTF-8; embedded NUL is valid for a literal, but not for a file path.

Example: `@1(ii)i=$0+$1` occupies only six bytes as a function record: `01 11 05 11 40 41` (ID, two-argument i-return header, packed parameter types i/i, add opcode, slot zero, slot one). The complete one-function file adds 5 bytes for magic/version and function count.

Limits: maximum input 16 MiB; IDs up to 2^31-1; binary node nesting limited to 200; individual decoded lists/argument counts capped at 100,000. Format version 1 is experimental; future versions should use a new version byte for incompatible changes.
