# Browser UI: scoped controls and events

Cicada's experimental `--web-ui` target compiles ordinary checked scalar
functions to real WebAssembly, with a small host ABI for native HTML form
controls. The author grants specific, numbered bindings in their markup.
Cicada handles calculations, validation, event decisions and persistent
per-mount scalar state. The reusable bridge connects those decisions to the
browser API; it does not recreate the application's logic in JavaScript.

This is a distinct opt-in scalar target, not a complete framework or a new
JavaScript runtime. The existing scalar, Canvas, borrowed-array and compact
array binaries retain their exact output. UI v1 remains scalar. To combine controls with compact arrays, select the
[combined UI and buffers ABI](web-ui-buffers.md). For scalar controls and Canvas in the same instance, use the explicit [stage ABI](web-stage.md) instead.

## A tiny reactive app

Create `double.cicada`:

```text
:names
@1:init()i=display(2,num(1)*2.0,1)
@2:event(id,kind)i=init()
```

Compile using the explicit standard UI prelude:

```sh
python3 cicada.py wasm double.cicada --web-ui --ui-prelude \
    --export init --export event -o double.wasm
```

HTML:

```html
<div id="app">
  <label for="price">Price</label>
  <input id="price" type="number" value="5" data-ci="1 number input">
  <output data-ci="2 text"></output>
</div>
<script type="module">
  import {mountUI} from "./cicada-ui.mjs";
  const ui = await mountUI(document.querySelector("#app"), "./double.wasm");
  // ui.destroy() when removing the component
</script>
```

The initial output is 10.0 and updates on input. Use a real browser and a
same-origin HTTP(S) server for the modular version, or pass compiled Wasm
bytes or a WebAssembly.Module to `mountUI` for an offline self-contained
document. Serve the module and [bridge](../web/cicada-ui.mjs) with the HTML.
The initial example intentionally accepts only finite numbers; a blank or
invalid numeric control should be handled as NaN in real app logic.

The module must expose `init()i` and `event(ii)i` (binding ID, event kind).
Return integer zero for a completed handler. The compiler validates the
signatures and writes the export names in the `cicada.ui.v1` custom section.
With explicit `--ui-init NAME` and `--ui-event NAME`, other exported function
names can be selected. No raw DOM element, event object or user keystroke
string is passed into Wasm.

Event codes are 1 (input), 2 (change), 3 (click). Only events explicitly
bound in trusted markup invoke the event handler. Programmatic writes
do not dispatch new events. There is no arbitrary event subscription,
HTML insertion, CSS selector chosen by Wasm, network, JS evaluation, or
native FFI in this ABI.

For opt-in live text editing, see [bounded UTF-8 UI slots](web-ui-text.md).
They reuse compact-buffer UI and scalar length state; legacy literal text
and scalar bindings remain unchanged.

## Standard bindings and concise source

`--ui-prelude` injects only the reviewed built-in declarations into
standalone source starting with `:names`. IDs 900000000–900000014 and
the following aliases are reserved when using it; a collision is rejected.
No other file or service is loaded. Unreferenced prelude imports are
omitted. The prelude is source-only; a prepacked AST must already contain
explicit declarations. Ordinary native `pack` does not grant permission
to the UI foreign namespace.

For a multi-module project, pin the reviewed [UI declaration
package](../packages/web-ui/) instead and write `:use ui;` and
`ui.display(...)`. This is the same allowlisted host ABI. It only works when
the Wasm build explicitly enables `--web-ui`; do not add `--ui-prelude` to
a project. The [Frame Budget manifest](../web-frame-budget.nproj) is a
working example combined with the [text package](web-text.md).

For programs that prefer explicit declarations, replace the prelude aliases
with prototypes such as:

```text
:names
@90:num(id:i)d=extern("cicada.ui","get_number")
@91:display(id:i,v:d,digits:i)i=extern("cicada.ui","format_number")
@1:init()i=display(2,num(1)*2.0,1)
@2:event(id,kind)i=init()
```

Build this with `--web-ui` (without `--ui-prelude`). The exact allowlist
and signatures are fixed; arbitrary `extern` declarations, print imports
and unsupported target combinations are rejected. Existing parser and native FFI
rules are unchanged.

| Prelude alias | UI import | Signature | Required DOM capability |
|---|---|---|---|
| `num` | get_number | (i)d | number |
| `setNum` | set_number | (id)i | write-number |
| `flag` | get_checked | (i)b | checked |
| `setFlag` | set_checked | (ib)i | write-checked |
| `label` | set_text | (ii)i | text |
| `display` | format_number | (idi)i | text |
| `hide` | set_hidden | (ib)i | hidden |
| `enable` | set_enabled | (ib)i | enabled |
| `invalid` | set_invalid | (ib)i | invalid |
| `memory` | state_i | (i)i | typed state slot |
| `remember` | put_i | (ii)i | typed state slot |
| `memoryD` | state_d | (i)d | typed state slot |
| `rememberD` | put_d | (id)i | typed state slot |
| `memoryB` | state_b | (i)b | typed state slot |
| `rememberB` | put_b | (ib)i | typed state slot |

A declaration such as `data-ci="1 number write-number input invalid"`
authorizes precisely those operations on the element. IDs are unique
positive signed-32-bit values. The root is a connected HTML element and
is not itself a binding. Maximum 512 descendants can be bound per mount.

- `number` and `write-number` allow only HTML inputs of type number or
  range; blank or invalid input returns NaN, not zero. The bridge does not
  treat min/max or business-domain validation as application logic.
  Numeric writes must be finite and representable by the control without
  native clamping or snapping; an inert clone verifies the value before
  mutating the real input.
- `checked` and `write-checked` allow only a checkbox.
- `text` allows an ordinary, dedicated leaf text element (e.g. output,
  span, p). `label(id,key)` uses a trusted literal table and sets
  `textContent`, never markup. `display(id,value,digits)` writes
  fixed-point decimal text, only finite numbers with magnitude less
  than 10^21 and 0–6 decimal places.
- `hidden` toggles the HTML hidden property on the documented
  ordinary tags; `enabled` toggles disabled on bound form controls;
  `invalid` sets or removes aria-invalid on bound numeric inputs or
  checkboxes. Labels, descriptions, live-status regions and keyboard
  behavior are authored with normal semantic HTML.
- `input`/`change` events are limited to numeric inputs and checkboxes;
  `click` only to buttons explicitly of type button, not navigation
  links or submit buttons. Password, file, email, hidden input types,
  arbitrary attributes, script/style and customized built-in elements
  are not granted the expected control capabilities.
- Successful write operations return 0. Unbound IDs, missing operations,
  invalid literal/state indices, invalid types or unsafe writes throw
  rather than claiming success. Scope and node type are rechecked every
  time. A modified attribute cannot enlarge an existing mount's
  permissions, and a node moved outside the root is denied.

### Per-instance state and lifecycle

The host caller can initialize a literal table and scalar state:

```js
const ui = await mountUI(root, bytes, {
  texts: ["Ready", "Enter a valid quantity"],
  state: [0n, 1.5, false],
  onError: error => { console.error(error); }
});
```

State indices and literal indices start at zero. State slots are copied
from the caller and typed by their initial value (BigInt = i64, Number =
binary64, boolean = b). They cannot be rebound to a different type.
Double state may represent IEEE NaN or infinity; formatting still
requires finite values. Each mount has its own state and literal table
(maximum 512 entries, literal length up to 4096 UTF-16 code units).
State persists across synchronous handlers, not across destruction or
page reload. There is no disk storage or general string type yet.

`ui.mounted` reports whether the handler/listener set is live.
`ui.destroy()` is idempotent and removes its listeners and claims.
Duplicate/nested claims on the same bound node are rejected. A failed
initialization rolls back listener/claim ownership; an event exception or
nonzero handler result stops the controller, removes listeners and calls
the host's onError callback. Successful earlier writes are **not**
transactionally undone. Host operations are available only during active
init/event calls, including denial during Wasm instantiation/start.
Reentrant events are ignored while a synchronous handler is active.
A disconnected root cannot keep writing to its former controls.

Mount trusted compiled modules and trusted app markup only. This bridge
provides a limited declared DOM capability interface; it is **not a
general adversarial code sandbox**. A malicious Wasm program could loop
forever and block the main thread. The host does not automatically
discover page forms or account fields; do not bind secrets or unrelated
controls into an app root. The served version retrieves its own module
from its same-origin URL with redirects rejected. Wasm code does not
choose network URLs or receive a network import.

## Fair Share: a real browser UI

```sh
python3 examples/web-bill/build.py
```

Open [Fair Share, standalone](../examples/web-bill/standalone.html) in a
real browser. The page embeds its module and reusable host; no fetch or
external asset is required. For the modular version, run
`python3 -m http.server 8000 --bind 127.0.0.1` from the repository root
and open `http://127.0.0.1:8000/examples/web-bill/`.

[The Cicada controller](../examples/web-bill/split.cicada) implements bill
and participant validation, tip and service-charge calculation, exact
integer paise distribution, tip removal/restoration via persistent state,
reset, and the resulting text/status updates. Bill values are limited to
₹0–₹1,000,000 and accepted only when within one millionth of a paise of
an integral paise count (a tolerance for binary64 input representation).
For example, a typed 1.005 rupees is rejected, rather than silently
rounding a three-decimal value. Tip and service percentages are rounded
to a paise independently; quotient and remainder distribute the final
integer total exactly, including ₹0.01 among three people. This is not a
general decimal-string parser. Native HTML labels, inputs, focus styling,
validation attributes and live status are provided by the markup.

The compiled UI controller is **1,229 bytes**. At the time of its original
measurement, the offline page was **19,365 bytes**; the shared host was
later extended and rebuilt without changing that Wasm controller. The [matched JS controller](../benchmarks/web-ui/reference.mjs)
is used only in verification, not by the production demo.

| Complete controller source | UTF-8 bytes | o200k tokens | cl100k tokens |
|---|---:|---:|---:|
| Cicada with standard UI prelude | 1,499 | 635 | 632 |
| Cicada with equivalent explicit declarations | 2,112 | 868 | 865 |
| Matched JavaScript reference | 1,937 | 630 | 627 |

The prelude cuts about 27% of the explicit Cicada source tokens. This
controller needs roughly the **same number of tokens as equivalent JS**
despite being about 23% smaller in bytes. These counts include ordinary
comments and formatting and exclude the reusable host libraries on both
sides. They are not AI billing or runtime-performance measurements;
the UI milestone is functionality, not a general faster-than-JS claim.

## Verification

The [eight Node/Wasm regressions](../tests/test_wasm_ui.py) exercise exact
host imports and entrypoint signatures, packed aliases, old binary identity,
per-mount state and lifecycle, invalid/tampered capabilities, rejected
start-routine access and foreign modules, exact bill comparison against
an independent JS controller over 120 seeded cases, event ordering,
whole-person and whole-paise validation, tiny split amounts, and restore/reset.

The [real browser verifier](../benchmarks/web-ui/verify-browser.cjs) tested
Chromium 156.0.8078.159 using the actual offline and served pages, desktop
and 390px mobile-touch layouts (four combinations), 20 seeded bill cases
per combination, keyboard, touch, labels, focusable controls, invalid
inputs and accessible error state. Nine real-DOM safety checks verified
duplicate claims, literal text rather than markup, unchanged values on
invalid range writes, listener cleanup, moved/disconnected targets,
unchanged ID permissions and rejected password input. No unexpected
network requests occurred. Physical Android/iOS, Firefox, Safari and
screen-reader behavior were not directly tested.

```sh
python3 -m unittest discover -s tests -p 'test_wasm*.py'
# With Playwright/Chromium and development tokenizer dependencies:
CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-ui/verify-browser.cjs
```

See the [browser and tokenizer receipt](../benchmarks/web-ui/verification.json).

For dynamic, actionable HTML rows see [bounded keyed lists](web-ui-lists.md).
