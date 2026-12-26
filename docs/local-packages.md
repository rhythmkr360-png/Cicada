# Local packages and the first Niral standard library

A project can now say **which local libraries it uses, exactly which versions it expects, and which bytes it has reviewed**. The compiler never contacts a registry, searches a user directory, downloads code or runs a package's install script. An ordinary build checks the lock and either uses that snapshot or fails; it never updates the lock for you.

For newer code, [std 0.2.0 and explicit source imports](stdlib-v02.md) add generic array algorithms and numerics while keeping the original version and its locked examples intact.

## Run the two included programs

From the repository root, with the reference frontend:

```sh
python3 niral.py run packages/report.nproj --ownership checked
python3 niral.py run packages/lookup.nproj --ownership checked
python3 niral.py test packages/report.nproj --ownership checked
python3 niral.py inspect packages/report.nproj std_arrays.copy_i64 --deps
```

The [sensor report](../packages/apps/report.nr) makes an independent copy of six readings, clips it to [0,80] and reports **2** adjusted readings, **3** at/above 25, clipped peak **80**, original peak **91**. The [inventory lookup](../packages/apps/lookup.nr) uses a different entry point with sorted duplicate IDs: first match **1**, insertion index **3**, **4** items at/above threshold, and **−1** for a missing ID. Both consume `telemetry@1.0.0`, which requires `std@0.1.0`. No numeric IDs or imports need to be rewritten when moving the workspace to another directory.

### What is in std 0.1.0?

These are [ordinary Niral source modules](../packages/std/), without new opcodes, numeric builtins, compiler special cases or implicit imports. Parameters borrow the caller's array; enable `--ownership checked` for the static borrow/release rules.

| Export | Signature | Contract |
|---|---|---|
| `std_arrays.find_i64` | `(Ii)i` | Linear scan; first exact match or −1, even when empty. Input may be unsorted. |
| `std_arrays.lower_bound_i64` | `(Ii)i` | Binary search on **nondecreasing** input; first index whose value is at least the key, or array length. Duplicates return their leftmost qualifying index. Sorting is a caller precondition; it is not checked or performed. |
| `std_arrays.copy_i64` | `(I)I` | Allocates an independent same-length copy. Caller owns the result and releases it. |
| `std_arrays.count_true` | `(B)i` | Number of true entries, zero for an empty array. |
| `std_arrays.sum_f64` | `(D)d` | Adds binary64 elements in input order, starting at +0.0. Not compensated or arbitrary precision. |
| `std_numbers.min_i64`, `max_i64` | `(ii)i` | Smaller/larger signed value by comparison, no subtraction that can overflow. |
| `std_numbers.clamp_i64` | `(iii)i` | Clamp value (argument 0) between endpoints (arguments 1 and 2), in either order. |

`telemetry` is a separate *example* application-domain library, not part of std. `readings.count_at_least_sorted` borrows sorted readings and counts those above or at a threshold. `readings.clamp_in_place` takes a writable borrow and returns the number changed. The examples do not claim a general binary-search speedup, a full standard library, or performance parity with another language.

The independent [text 0.1.0](web-text.md) package also runs as ordinary
checked native code or as a linked Wasm dependency. Wasm projects with
host-only declarations can validate and refresh a reviewed lock using
`python3 cicada.py lock app.nproj --target wasm`; actual builds still
require explicit target capabilities.

## Add a local dependency

1. Put the package files in a dedicated directory **below** your project manifest, e.g. copy the repository's `packages/std/` to `vendor/std/` in your project. Location is explicit; there is no global installation.
2. Pin its package manifest and exact version in your `.nproj`. Use the ordinary `module.export` name for an imported function:

   ```json
   {
     "format": 1,
     "modules": {
       "app": {"id": 0, "file": "app.nr", "imports": {"10":"std_numbers.clamp_i64"}}
     },
     "packages": {
       "std": {"path":"vendor/std/std.npkg", "version":"0.1.0"}
     }
   }
   ```

   For instance, `@0()i{!@10(12,0,10);^0;}` prints `10`.

3. Review the sources, then run `python3 niral.py lock app.nproj --ownership checked`. This validates the graph and writes **app.nlock** atomically. Commit the lock, manifest **and vendored source/descriptors**. Use ordinary `check`, `run`, `test`, `pack` or `build` in CI, not `lock`.

If two programs use the same dependency tree they get the same lock bytes, even with different entrypoints, working directories or pin order. Their lock files remain separate: explicitly updating one does not alter the other's snapshot. Application source edits do not require relocking. A reviewed dependency change, even its comments, does: update its version/pins as appropriate, relock, and inspect the diff. Sources and descriptors can be plain text or supported packed units; hashing uses their **raw bytes**. For cross-platform checkouts preserve the committed line endings. Platform/toolchain or build options are not recorded in this dependency lock.

## Package descriptor and import graph

[The example telemetry descriptor](../packages/telemetry/telemetry.npkg):

```json
{
  "format":1, "name":"telemetry", "version":"1.0.0",
  "modules":{"readings":"readings.nmod"},
  "requires":{"std":"0.1.0"}
}
```

- Every pin is `{"path":"local/name.npkg","version":"MAJOR.MINOR.PATCH"}`. Version components are canonical nonnegative decimals (1–9 digits, no leading zeros unless zero). No branches, aliases, ranges, pre-releases, build metadata or “latest”. The source manifest must agree on package name and version. Package names are lowercase ASCII letters followed by up to 63 lowercase letters, digits, hyphens or underscores.
- The root supplies a pin for the entire dependency set, **including transitive dependencies**. Two consumers must agree on one exact version of a package. Missing/conflicting versions and dependency cycles are errors, even if the affected module is unused. This is verification of an explicitly vendored graph, not automatic version selection.
- A package exports at least one module by a reusable `.nmod` descriptor path relative to the `.npkg`. Public functions are still individually declared in `.nmod`; no implicit function exports. A library module may import sibling modules or modules from directly declared packages, never from the application or an undeclared transitive package. The application can import from the pins it declares.
- Existing project-wide module names and explicit namespace IDs must remain unique. Package modules cannot own namespace 0. If two vendors choose the same module name/namespace, the compiler rejects the graph rather than silently renumbering public IDs. See [module IDs, imports and linking](local-modules.md).
- Package directories are disjoint, non-nested and below the project; paths cannot escape or use symlinks. Application units cannot adopt files inside a pinned package as editable app sources. Linked duplicate input files, nonregular inputs, malformed/duplicate keys and duplicate IDs are rejected. Limit: 64 packages, 256 modules total, 256 KiB per descriptor, 512 KiB for the lock, 16 MiB combined. Only explicitly listed inputs are read.
- A project without `packages` needs no lock and keeps its old behaviour. A sibling `.nlock` without a `packages` declaration is diagnosed rather than silently ignored. To express “no dependencies”, `"packages":{}` is valid with an empty lock.
- `inspect`, `index` and structured edit-context origin records include package name and version for package-owned symbols. `patch` can update application symbols, but will not mutate a locked dependency. Maintainers can edit the vendored source deliberately, review it and relock, or keep a separate local authoring project.

## What the lock guarantees (and does not)

The version, relative path, exact package requirements and SHA-256 of every package manifest, module descriptor and source are checked against the same input snapshot used for compilation. Builds do not silently rewrite an existing lock. When first locking or updating, type/ownership validation happens before an atomic replacement; invalid graphs or failed checks leave the old lock untouched.

Trust and review the lock itself. These are content checksums, **not signatures** and not proof that a dependency is safe, authentic or correctly implemented. Keep compiler inputs stable while building; this is not a multiwriter filesystem transaction. Source formatting/comments are intentionally part of the snapshot, unused files are not. Bringing a flattened `.nb` directly to the compiler bypasses project metadata by design: it is its own input, not an archive of the package lock.

This feature is in the optimizing reference frontend. The native self-hosting stage1 compiler does not parse `.nproj`, `.npkg` or `.nlock`, nor does it compile the new aggregate-heavy examples. Existing flat and manifest-free compiler paths remain available. There is no public registry, solver, package download/publishing, dynamic loading, install hook, allocator redesign, ownership-model extension or new backend.

## Repeat the verification

```sh
python3 -m unittest discover -s tests -p test_local_packages.py -v
python3 benchmarks/local-packages/verify.py --baseline /path/to/8caa85b --output /tmp/packages.json
```

The [receipt](../benchmarks/local-packages/verification.json) compares both applications after relocating and regenerating locks, all four native optimization modes against their flattened representations on the previous compiler, the C reference backend and eight embedded tests. The new independent oracle checks 480 search/count results against Python list and bisect semantics, including duplicates, empty input, and both signed-64 extremes. The receipt also repeats the pre-existing packed/native, eight-worker, validator-checked shader and native-bootstrap parity checks.
