# Bounded keyed lists on the web

[Reading Queue](../examples/web-reading-queue/standalone.html) filters a shelf while you type.
Pin a title to move it to the top, remove it, or restore the shelf without clearing your search.
Search ignores ASCII letter case; other characters must match exactly (no locale case folding
or Unicode normalization). State is local to the open page, not stored across reloads.
Download the standalone HTML and open it in a browser, or run:

```sh
python3 examples/web-reading-queue/build.py
python3 -m http.server 8000 --bind 127.0.0.1
# http://127.0.0.1:8000/examples/web-reading-queue/
```

The [Cicada source](../examples/web-reading-queue/queue.cicada) owns search, matching,
pin state, removals, ordering, row keys, field spans and result count. HTML and CSS own
structure and appearance. The small application bootstrap declares buffer sizes,
bindings, initial titles and status messages. A reusable JS adapter creates and
reconciles the actual DOM. No JavaScript callbacks per title, app-created HTML strings,
framework, or new compiler opcode is required. This is a bounded list primitive,
not arbitrary DOM manipulation or a general component system.

## Authoring contract

Use the existing compact UI module and the same `init(buffers...) -> i` and
`event(binding,kind,buffers...) -> i` signatures. Existing touch/keyboard control
events keep their old meanings. New opt-in list actions arrive as `kind == 4`.
Supply an initially empty HTML `<ul data-ci="3 list" tabindex="-1"></ul>` (or `ol`)
inside the normal bound root. The trusted author sets the identifier, fixed maximums,
column count and fixed button labels, never the Wasm module. Example for two text fields:

```js
const lists = [{
  id: 3, columns: 2, actions: ['Pin / unpin', 'Remove'],
  rowsSlot: 3, bytesSlot: 4,
  countState: 1, bytesState: 2, keyState: 3, actionState: 4
}];
// Pass lists to mountUI, alongside buffers, state, and optional textBuffers.
// slots 3 and 4: {storage:'u32', length:64*5}, {storage:'u8', length:4096}
// state[1], [2], [3], [4] must be initial signed i64 (JS BigInt).
```

The row table is flat: `key, offset0, length0, offset1, length1, ...` in display order.
The first logical row starts at element zero. A nonzero unsigned 32-bit key identifies
one item, not a transient row position. Keys must be unique in each list. Fields are
literal UTF-8 spans in the byte buffer: no URLs, markup, attributes, selectors, or
module-specified buttons. Each event and initialization **must** publish the row
count and logical byte length through `ui.remember`. The host clears both lengths
to -1 before each call and checks all bounds before showing new list/text contents.
Repeated/shared byte spans are fine within the decode-work cap. Empty lists, empty
fields, non-ASCII text and a deliberate leading U+FEFF are preserved.

For a button action, the same handler reads the stable row key and the **one-based**
button number using `ui.memory(keyState)` and `ui.memory(actionState)`. Only the
currently owned button can cause that action; old detached buttons cannot impersonate
a row even if its key reappears. Both states start at zero on ordinary events and init.
Rows that survive reordering keep their actual DOM nodes. Keyboard focus follows a
surviving button; after deletion it moves to the same action on the nearest remaining
row by position, or to an empty list if the author made it focusable. Filtering out a row
removes its node; filtering it back in creates a new node with that key.

**Limits:** 1–8 declared lists, up to 512 rows each, 1–4 columns, 0–4 distinct action
labels of at most 64 UTF-16 code units. The zero-initialized row table must be `u32`
and an exact multiple of the row stride; the zero-initialized byte pool must be `u8`
and at most 1 MiB. Total text decoded per list per handler is also capped at 1 MiB.
Each list claims two exclusive compact slots and four distinct i64 state indices;
none may overlap another managed list or managed text input/output. A public buffer
read returns a copy; writing to a list-owned buffer from the controller is rejected.
The original compact ABI still limits the whole mount to 16 slots.

**Failure behavior:** list lengths, keys, text ranges and strict UTF-8 for every
list are validated before publishing list/text output. Invalid module output is
fatal: the mount releases its loans/listeners and removes its still-owned rows in
scope. Existing scalar host writes are not transactional. A recoverable input-length
error from the text binding instead leaves the previous valid results on screen.
Destroy is idempotent; no list-owned nodes or listeners are reused on remount.
Use trusted modules/markup and do not mutate managed rows from another renderer.
This is not a security sandbox for hostile code or an untrusted page.

## Concise declarations

The optional `layout` syntax generates the exact same checked slot plan. It is
mutually exclusive with explicit `buffers`, `textBuffers` and `lists`. Initial
author state may still be passed as `state`; managed i64 states append to it in
declaration order. Typed buffers appear in the handler in the same order. For
example, Reading Queue's app bootstrap now uses this declaration:

```js
layout: [
  source,                              // u8 typed initial data; slot 0
  ['input', 1, 128],                    // slot 1, length state 0
  ['u8', 64],                          // slot 2
  ['list', 3, 64, source.length + 6, 2, ['Pin / unpin', 'Remove']]
  // slots 3/4; count/byte/key/action states 1,2,3,4
]
```

A supported typed array creates an owned compact allocation with that data;
`['u8'|'u32'|'i64'|'f64'|'bool', capacity]` creates a zero-filled array.
`['input'|'output', bindingId, byteCapacity]` allocates a u8 slot plus an
i64 length. `['list', bindingId, maximumRows, byteCapacity, columns, actions]`
allocates both row/pool arrays and four consecutive i64 states. Raw slot
objects remain available (for example, initial boolean data); inference never
overrides an explicit compact storage contract. Malformed shorthand or mixed
plans fail through the same metadata checks as the explicit form.

## Generic reconciliation improvements

- Copy only the logical output prefix, never expose a Wasm memory view.
  Every current byte is compared exactly with the previous snapshot; unchanged
  pools reuse validated decoded spans. The per-list cache caps retained span
  bytes at 1 MiB and entries at 2,048, in addition to the bounded pool snapshot. Changed logical bytes invalidate the cache.
  Row keys, offsets, lengths and decode-work limits are still checked on
  every handler, and actual node text is compared before writing.
- Actual synchronous DOM mutation records (`MutationObserver.takeRecords()`)
  trigger affected-row or full scope checks, including mutations made before
  the next microtask or during browser focus/blur. Changes to generated
  button types, row structure, text and ownership remain checked. Unknown
  records, a large pending batch, the absence of a browser observer, or
  heavy insert/remove churn all fall back to the full scope scan. During
  heavy churn the observer is disconnected only with a mandatory full
  validation on the next handler. No caller-provided revision flag is trusted.
- Keep a longest increasing subsequence of surviving row positions when
  reordering, moving the minimum number of existing row nodes. Clone a
  privately constructed static template and insert contiguous new rows as
  a fragment. No HTML string is generated. All 120 permutations of five
  keys were tested against an independent brute-force move-count oracle.

## Evidence and comparison

[The demo receipt](../benchmarks/web-reading-queue/verification.json) records
exact files and samples. Reading Queue retains its byte-identical 3,133-byte
Wasm module. Its complete offline page is 51,950 bytes including the larger,
reusable host adapters. Older standalone HTML that embeds the shared UI or
compact bridge is regenerated; the Wasm ABI and prior Wasm binaries are unchanged.

Chromium 156 passed the offline and HTTP demo plus the independent JavaScript
reference at both a 1,120px desktop and a 390px touch viewport. Checks cover
pin/remove/restore, exact Unicode/markup-looking text, UTF-8 limit recovery,
keyboard action/focus and synthetic composition. The offline file made no
network requests. The list optimization verifier also used an independently
compiled module to test same-length byte changes, malformed UTF-8, synchronous
DOM mutations, detached/reinserted rows, focus callback mutations, record
overflow and the full-scan fallback during churn. No physical Android phone,
Safari, Firefox or assistive technology was tested.

A separate [instrumented baseline profile](../benchmarks/web-list-optimization/profile.json)
accumulated about 1,138 ms in scope checks, 976 ms in row decode/validation,
955 ms in DOM publication, 79 ms copying buffers and 162 ms calling Wasm
(including its host calls) over 7,822 invocations. Instrumentation adds timing
overhead; the aggregate breakdown identified the host, not arithmetic in
Wasm, as the primary optimization opportunity. It is not a release benchmark.

[The paired optimization receipt](../benchmarks/web-list-optimization/verification.json)
compares the original host at commit `401d1f2`, the optimized host with the
**same** Wasm, and the ordinary keyed JS reference, alternating timing order in
the same Chromium session. Values are warm milliseconds per event (24 rounds,
36 events per timed block) including actual DOM writes into attached hidden
lists. The benchmark checks exact output after every block; the demo verifier
additionally checks exact output after 160 seeded mixed actions.

| Titles | Workload | Original | Optimized | JS |
| --- | --- | ---: | ---: | ---: |
| 64 | Unchanged result | 0.158 | 0.028 | 0.035 |
| 64 | Changing search | 0.204 | 0.188 | 0.176 |
| 64 | Pin/unpin reorder | 0.236 | 0.069 | 0.061 |
| 256 | Unchanged result | 0.468 | 0.117 | 0.104 |
| 256 | Changing search | 0.664 | 0.622 | 0.397 |
| 256 | Pin/unpin reorder | 0.847 | 0.286 | 0.250 |

The improvement is largest where keys stay stable. Search remains slower than
JS when many nodes are created or removed. Repeated fresh mounts, including
initial Wasm compilation/instantiation and list creation from preloaded bytes
and code, were 1.25 → 1.75 ms for 64 rows and 2.05 → 2.20 ms for 256 rows
(JS 0.55 and 1.55 ms). Those are not cold-network/startup metrics, and browser
caches may help. Neither experiment includes paint, network or human/device
input latency. These are measured improvements over the earlier Cicada host,
not a claim of universal web performance superiority.

For `o200k_base`, the controller plus generated-plan authoring cost changes
from **1,020 to 914 tokens**: 557 controller + 290 bootstrap + 67 manifest,
versus **934 JS** (815 controller + 119 bootstrap). The generated lock adds
200 more tokens if read by the model. Shared HTML/CSS, reusable bridges,
libraries, binaries and tests are excluded from that app count. The complete
measured bridge sources add 11,583 o200k tokens
(`cicada-ui` 5,392, `cicada-ui-lists` 3,405, `cicada-ui-buffers` 958 and
`cicada-compact` 1,828), plus the 339-token UI package (11,922 total). That is a one-time/library source cost if a model
needs all implementation details, not a per-app or actual billing estimate.
Alternate-tokenizer and per-file counts appear in the demo receipt.

```sh
python3 -m unittest discover -s tests -p 'test_wasm_ui*.py'
# Optional: Node with Playwright, Python with tiktoken, and Chromium.
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-reading-queue/verify-browser.cjs
# Requires the pinned earlier public commit in local git history.
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-list-optimization/compare.cjs
# Add --profile to instrument the pinned baseline host, separately from timings.
```
