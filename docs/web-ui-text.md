# Live UTF-8 text buffers for browser UI

Cicada's existing checked [compact array UI](web-ui-buffers.md) can
now accept bounded editable text and display dynamically generated text.
A page explicitly opts in with `textBuffers`; it uses the same Wasm
signatures and scalar state imports as before. No new compiler opcode,
Wasm ABI section, general-purpose string runtime or JS evaluation is needed.

## Try Plain Outline

```sh
python3 examples/web-outline/build.py
python3 -m http.server 8000 --bind 127.0.0.1
# Open http://127.0.0.1:8000/examples/web-outline/
```

Or download the [offline editor](../examples/web-outline/standalone.html)
and open it in a browser. Type or paste a document into the left panel.
The editor compiles the [ordinary Cicada controller](../examples/web-outline/outline.cicada) and reuses the [text package](web-text.md) plus the same logical-span outline functions used by the
independent source example. It removes one heading or quote prefix per
line, drops a single leading BOM, normalizes line endings, and preserves
other Unicode scalars, punctuation and blank lines. `# Room` becomes
`Room`, while `Room #7, 2 * 3.` stays unchanged. This is not a complete
Markdown renderer. Both Unicode scalar counts and UTF-8 byte counts
are shown, not grapheme counts. Browser controls may already normalize
line endings before Cicada receives them.

The demo's maximum input is 65,536 UTF-8 bytes (64 KiB, not necessarily
65,536 characters). It preserves the last accepted preview if text is
too long or contains an unpaired UTF-16 surrogate. The page does not
send the document anywhere or save it to storage.

## Contract

In a trusted page, declare input and output separately:

```html
<main id="app">
  <label for="draft">Document</label>
  <textarea id="draft" autocomplete="off" data-ci="1 utf8-input input"></textarea>
  <pre data-ci="2 utf8-output"></pre>
</main>
```

Use existing compact UI handlers taking two borrowed `I` arrays. In this
example, a short echo copies bytes to a distinct array:

```text
:names
@1:init(src:I,dst:I)i{
 n:=memory(0);?n<0||n>l(src)||n>l(dst):^1;
 for j in n{dst[j]=src[j];}
 ^remember(1,n);
}
@2:event(id,kind,src:I,dst:I)i=init(src,dst)
```

Compile with the existing `--web-ui --web-compact --ui-prelude
--web-layout init=u8,u8 --export init --export event` flags
and load the host:

```js
import {mountUI} from "./web/cicada-ui.mjs";
const app = await mountUI(document.querySelector("#app"), "./echo.wasm", {
  buffers: [{storage:"u8",length:4096}, {storage:"u8",length:4096}],
  state: [0n,0n],
  textBuffers: [
    {id:1,slot:0,lengthState:0,direction:"input"},
    {id:2,slot:1,lengthState:1,direction:"output"}
  ],
  onTextError(error) {
    // Recoverable bad input, no handler ran. error.binding identifies the field.
    console.log(error.message);
  }
});
// app.destroy() removes input, composition and other listeners and releases slots.
```

Here `slot` is a zero-based index into the ordered `buffers` array.
`lengthState` indexes a dedicated signed-i64 `state` entry; it carries
the logical number of bytes in that fixed-capacity slot. `id` is the
declared numeric binding ID. All three must be unique across text
bindings, and every declared UTF-8 binding must be mapped exactly once.
Specs are copied at mount. A managed slot must be a zero-initialized
`u8` allocation with an explicit length (no supplied data), no more
than 1 MiB per slot; the existing combined 16-slot/256-MiB constraints
also apply. Other ordinary UI controls and compact buffer slots may
share the instance.

### Before and after each handler

1. At init and every accepted event, the host stages all input strings
   as exact UTF-8. Oversize and **lone surrogates** reject instead of
   truncating or silently using U+FFFD. After all input fields pass,
   it copies them into their separate slots, clears unused input
   tails and sets their length state. A bad field on an event calls
   `onTextError` with no changed slots/lengths or handler effects.
   The edited DOM field is not reverted. Bad initial input rejects the
   mount; correct it and retry.
2. Each output length is reset to −1. A successful handler must set
   every output length to 0…capacity, even for empty output. The
   destination bytes are prepared by the compiled app. Full-capacity
   arrays are not strings: use the actual length, not `l(src)`,
   and respect source/destination bounds.
3. After the handler returns success, the host validates each output
   length and decodes every prefix with a strict UTF-8 decoder.
   Actual U+FEFF is preserved; no replacement or implicit BOM
   removal occurs. Only when **all** dynamic outputs are valid does
   it assign their `textContent`. A trap, nonzero return, bad output,
   or invalid/detached binding stops the controller and releases its
   claims; correct the problem and remount. Other scalar DOM effects
   already made by the handler are not rolled back. Output atomicity
   is validation of this dynamic text group, not a fully transactional DOM.
4. While composition is active, input events are suppressed. On the
   composition end, the host processes the committed value; an
   immediately following input of that same value is not processed
   twice. Synthetic CompositionEvents were verified in Chromium; real
   operating-system keyboards and IMEs remain untested.

Managed slots cannot be replaced through `app.writeBuffer`. Trusted
idle host diagnostics can still snapshot them with `readBuffer`, which
returns a copy (including any unused capacity). Reentrant handlers,
buffer access and destruction during input validation, the synchronous
call or output publication are blocked. The compiler's existing
checked UI compact borrowed-array rules and bounds checks still apply.

### Scope and safety

Only explicitly bound ordinary text-type `input` or `textarea` elements
are eligible. Named/form-associated inputs, autocomplete values other
than `off`, contenteditable, customized elements and non-text types
(password, file, hidden, email, telephone, etc.) are rejected.
Binding eligibility is checked again before reading a changed field,
including at composition commit and duplicate suppression. Authors
must not mark confidential/sensitive fields as text bindings; plain
text itself has no inherent sensitivity label.

UTF-8 output is restricted to approved HTML text-only elements (including
`pre`), not arbitrary elements, attributes, HTML, CSS, selectors,
JS or network. A UTF-8 output cannot also be a scalar text/event binding.
A string resembling an HTML element is literal text. Use an accessible
label/description; don't rely on a visual preview for status messages.

These checks protect ordinary trusted applications against accidentally
bad inputs, bounds and lifecycle errors. The Wasm/markup/host code must be
trusted; malicious scripts can access their own DOM and malicious modules
can perform unbounded synchronous computation. There is no sandbox for
untrusted apps and this does not provide browser-side encryption.


## Measurements

The [recorded Chromium verification](../benchmarks/web-outline/verification.json)
checks the compiled editor offline and over HTTP in desktop and 390 px
touch layouts. The cases cover empty and 65,536-byte inputs, multilingual
documents, malformed surrogate pairs, byte-capacity overflow, composition
commit, keyboard editing, recovery, literal HTML-like text and no
unexpected requests. A separate page runs the matched ordinary
[JavaScript controller](../benchmarks/web-outline/reference.mjs)
and [its bootstrap](../benchmarks/web-outline/reference-bootstrap.mjs).

For a 38,890-byte synthetic multilingual document, the median warm
synthetic assignment + input + result event was **2.088 ms** in Cicada
and **2.113 ms** in JavaScript, with Cicada lower in 13 of 20 paired
batches (12 events each). They are effectively comparable for this
workload. The timer includes input validation, UTF-8 conversion/copies
and parsing where used, processing and writing the preview and counts
to attached hidden panels. It excludes layout/paint, startup, physical
keyboards, actual IME timing, phone hardware and profiling other browsers.
No overall performance advantage is established.

| Authored app-specific source | o200k_base | cl100k_base |
|---|---:|---:|
| Cicada event controller | 116 | 116 |
| Cicada page module script | 290 | 275 |
| Cicada project manifest | 137 | 137 |
| **Cicada subtotal with reused dependencies** | **543** | **528** |
| JS reference controller | 486 | 469 |
| JS reference page bootstrap | 153 | 140 |
| **JavaScript subtotal** | **639** | **609** |

Cicada's new app-specific source plus imports, configuration and glue uses
96 fewer o200k tokens (15%). That counts the existing outline-processing
module as reused. Including its full source (427/425 tokens) would make
Cicada's subtotal **970/953**, more than JS. The separate reusable text
package (1,114/1,113), UI declarations (339/339) and browser hosts
(7,169/7,041) have their own costs. The generated lock is 385/386.
Counts include formatting and comments; shared HTML/CSS, build machinery,
package descriptors and browser engine internals are not counted on either
side. They measure source text, not billing or coding correctness.
The [receipt](../benchmarks/web-outline/verification.json) records each
source file individually. The compiled Wasm is **3,399 bytes**, and the
offline page is **37,570 bytes** including the shared adapters.

```sh
python3 -m unittest discover -s tests -p 'test_wasm_ui_text.py'
# Browser verifier requires Playwright, Chromium and tiktoken:
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-outline/verify-browser.cjs
```

For dynamic, actionable HTML rows see [bounded keyed lists](web-ui-lists.md).
