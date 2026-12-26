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

## Evidence and comparison

[The receipt](../benchmarks/web-reading-queue/verification.json) records the exact
files and samples. Reading Queue compiles to 3,133 bytes of Wasm; the complete offline
page is 42,734 bytes, including generic adapters, markup and styling. Prior Wasm ABIs
are unchanged. Older standalone **HTML** files that embed the shared UI bridge are
regenerated; their applications do not load the new list adapter.

- Chromium 156 passed the offline and HTTP demo plus the independent JavaScript
  reference, each at a 1,120px desktop and a 390px touch viewport. Tests cover pin,
  remove, restore, exact Unicode/markup-looking text, UTF-8 limit recovery, keyboard
  action/focus and synthetic composition. The offline file made no network requests.
  No physical Android phone, Safari, Firefox or assistive technology was tested.
- Cicada and [plain JS](../benchmarks/web-reading-queue/reference.mjs) produced the
  same visible rows, pinned labels, button labels and counts after **160 seeded actions**
  on a 64-title shelf. On that shelf, 20 paired timing rounds (12 input events each)
  measured a median **0.154 ms** per Cicada event and **0.100 ms** for JavaScript
  (Cicada won 6/20). **JS was faster here.** Includes search, copies/decoding and DOM
  writes in attached hidden lists, not startup, rendering/paint or physical typing.
- Counting `o200k_base`, the Cicada controller is 557 tokens and the JS reference
  controller 815, but their responsibilities differ. A more useful authoring count is
  **1,020 Cicada** (557 controller + 396 application bootstrap + 67 project manifest)
  versus **934 JS** (815 controller + 119 bootstrap), including the same initial titles.
  The generated lock adds another 200 tokens if sent to the model. Shared HTML/CSS,
  reusable bridge/library code, generated binaries and test code are excluded from
  that comparison; bridge and alternate-tokenizer counts are listed separately in
  the receipt. Not a measured AI billing, correctness or edit-cost claim.

```sh
python3 -m unittest discover -s tests -p 'test_wasm_ui*.py'
# Optional: Node with Playwright, Python with tiktoken, and a Chromium executable.
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-reading-queue/verify-browser.cjs
```
