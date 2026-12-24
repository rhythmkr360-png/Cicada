# Local modules and imports

Two libraries can both call their helper `@2` without stepping on each other. A consumer calls a short local numeric alias. Only names exported by the other library are visible; ordinary Niral source and the binary AST have **no new syntax or opcodes**.

## Run the example

The [sensor report](../examples/air-monitor/report.nproj) uses two analysis libraries, both with local functions `@1` and `@2`. One computes an integer mean; the other finds the largest rise. Both import the same nonnegative-value helper. The readings 12, 19, 15, 26 should print **18** and **11**. A [second program](../examples/air-monitor/calibrate.nproj) reuses the unchanged mean and math libraries with readings −6 and 6; after treating negative readings as zero it prints **3**.

```sh
python3 niral.py run examples/air-monitor/report.nproj --ownership checked
python3 niral.py test examples/air-monitor/report.nproj --ownership checked
python3 niral.py run examples/air-monitor/calibrate.nproj --ownership checked
```

## Declare a library once; choose imports explicitly

A project ends in `.nproj`. Put its source tree under the manifest's directory. In this small example the entry program calls `@10`:

```json
{
  "format": 1,
  "modules": {
    "app": {"id": 0, "file": "app.nr", "imports": {"10": "math.nonnegative"}},
    "math": "lib/math.nmod"
  }
}
```

`app.nr`:

```
@0()i{!@10(-4);^0;}
```

`lib/math.nmod` is a reusable descriptor:

```json
{"id":3,"file":"math.nr","exports":{"nonnegative":1}}
```

`lib/math.nr`:

```
@1(i)i{?$0<0{^0;}^$0;}
```

Another project can point at the same `.nmod` without restating that library's imports/exports. Module definitions may also be written inline in the project, like `app` above. A descriptor's source path is relative to **that descriptor's directory**. In a module-only project, the application declares every linked module, including transitive dependencies. For reusable bundles with exact versions and content locks, see [local packages](local-packages.md). Neither mode scans a directory or fetches a package.

- `id` is an explicit numeric namespace. Exactly one module takes namespace 0; its local `@0()i`, when present, is the executable entry. Library-local `@0` is an ordinary function, not an entry. A project without an entry may be checked or packed as a library.
- `exports` maps a public name to a **defined local function**. Unlisted functions remain private. Tests, imported aliases and the executable entry cannot be exported. A function can have more than one public name.
- `imports` maps a decimal string containing a local call ID to `module.export`. An alias cannot shadow a local function or test. Importing A does not expose A's imports or private helpers. A missing import is an error even if a different module happens to define the same number. No implicit re-exports.
- Function recursion within a module is permitted; a cycle between modules (including a self-import) is rejected with its import path. Duplicate object keys, namespace IDs, source/descriptor files, missing dependencies and private/missing exports fail before code generation.
- Project and public names are 1–64 character ASCII identifiers. Static input paths must use ordinary slash-separated relative names: no absolute paths, drive letters, `.`/`..` components, symlinks, or duplicate files. Inputs must be regular files. Each manifest/descriptor is at most 256 KiB; all project inputs together at most 16 MiB; up to 256 modules.

## Stable IDs and tooling

An authored ID remains unchanged in its source or local packed unit. The linked ID is `(namespace_id << 16) | local_id`; neither alphabetic order, traversal order, sibling count nor unrelated edits can renumber it. Project mode allows namespace IDs 0–32767 and local function/test IDs 0–65535. The pre-existing flat mode still accepts the full 31-bit ID range. Keep a published namespace number and its public local IDs stable. Changing a public numeric ID is an ABI change even if its name stays the same.

```sh
p=examples/air-monitor/report.nproj
python3 niral.py index "$p" --query levels.mean --limit 1
python3 niral.py inspect "$p" levels.mean --deps
python3 niral.py edit-context "$p" 'levels.@2' --runnable --tiny
python3 niral.py pack "$p" -o /tmp/report.nb --ownership checked
python3 niral.py unpack "$p" -o /tmp/report.nr --ownership checked
```

Selectors can be a public name (`levels.mean`), a qualified local function/test (`levels.@2`, `levels.&3`), or the linked number. Qualified private functions are available to **authoring tools** for inspection, not to another module's import table. Index rows identify the owner, source path, descriptor and local ID. Inspect and edit-context show both flattened code and the target's local definition/used imports. The call graph includes direct calls **and** literal kernel references in `x21`, `x22`, `x23`. Plain integers, system opcodes and variable slots are never relocated.

To edit the owning file, obtain the linked digest from `inspect`; pass it as `--expect` with a **local-ID** expression or definition, for example:

```sh
python3 niral.py patch "$p" 'levels.@2' --expect "$digest" --expr '@10($0)' --ownership checked
```

The patch is validated by reparsing the prospective source or local packed bytes, relinking all modules, and checking all callers and (when selected) whole-program ownership. Only the owning file is atomically replaced; a stale digest, type error or invalid borrow leaves it alone. The digest covers the linked function definition, not a lock on the whole workspace. Do not use the patch tool as a concurrent multiwriter transaction.

## Compatibility and limits

The linker sorts definitions by namespace and local ID. It rewrites references once, before type checks, ownership analysis, optimizer passes and code generation. Flat `.nr` / `.nb` files and the existing manually linked `--lib` mode are unchanged; do not mix `--lib` into a manifest project. `pack` writes an ordinary flattened NRL-v1 program. It does not archive the module graph; keep the manifest, descriptors and local source together for future edits. The Python reference API `niral.load(project_path, ownership='checked')` returns linked functions and no single source-text string.

The module linker provides static **local linking in the reference frontend**. A separate [optional package layer](local-packages.md) adds exact vendored pins and a lock; neither layer is an internet registry, remote resolver, separately compiled object format, optimizer or runtime isolation mechanism. The small native stage1 compiler does not read project manifests; it can only consume flattened programs within its existing language subset.

[Reproducible controls and output digests](../benchmarks/module-projects/verification.json) compare the four-module program against its flattened text and packed form on the pre-module compiler at four optimization settings. Historical packed/native, eight-worker, GPU shader and bootstrap outputs are included. To repeat: run `python3 benchmarks/module-projects/verify.py --baseline /path/to/389b074 --output /tmp/modules.json` with the documented Rust and SPIR-V tools available.
