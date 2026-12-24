# Inspect Niral by meaning, not just numeric ID

Niral still compiles stable numeric function IDs and slots. An optional JSON
sidecar tells `index` and `inspect` what selected IDs mean. It is never needed
to build, never inserted into the packed AST, and does not change function
digests. Existing commands produce their usual output without `--symbols`.

```sh
python3 niral.py index examples/demo.nr --tiny --symbols examples/demo-meaning.json
python3 niral.py index examples/demo.nr --tiny --symbols examples/demo-meaning.json --query "wraparound"
python3 niral.py inspect examples/demo.nr add --tiny --symbols examples/demo-meaning.json
python3 niral.py inspect examples/demo.nr main --deps --symbols examples/demo-meaning.json
```

The second command emits a short comment followed by the exact Niral function:

```text
# @1 add(left, right) | Add two i64 integers with wraparound. | returns: signed i64 sum | example: @1(20,22) = 42
@1(ii)i=$0+$1
```

An entry is either a plain summary string (the original sidecar convention)
or an object with any of: `name`, `summary`, `params`, `returns`, and `example`.
Names are unique ASCII identifiers and work as alternatives to numeric IDs in
`inspect`. The optional parameter list follows positional slot order. Repeat
`--symbols` to use multiple files; when adding a library with `--lib`, notes can
also describe its function IDs.

Use `index --query TEXT` with at least one sidecar to filter names and descriptions instead of loading the entire index. It returns up to three entries by default; change this with `--limit`. It only searches the supplied notes, not unnamed functions.

Use the compact index to choose a function and then fetch only that function
or its dependencies. JSON output exposes the optional notes under `meaning`.
The comments and names describe intended behavior; the compiler does not
interpret them. They are not source aliases. Edits still use numeric IDs and
function digests. This is targeted retrieval, not proof of lower token use:
measure full prompts, follow-up context, and failed edits when comparing.

See the [measured editing-context benchmark](context-benchmark.md) for when this saves context and when reading the whole file is smaller.
