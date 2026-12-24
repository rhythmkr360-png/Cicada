# Checked lexical ownership cleanup

Use `using` for a local owned array or flat record that should be released automatically at the end of its lexical scope.

```text
using readings:I=map j in 5:j*j;
!readings[4];
```

Run this as a script with `python3 cicada.py run readings.nr --ownership checked`. It prints `16`, then the compiler-generated release runs before the implicit successful exit.

A type annotation is optional when the initializer already has a concrete aggregate type:

```text
using values:=I(5);
using stats:=r(id)(5,2.5);
!stats[0];
```

Typed map initializers still require their declared array type. The new form works in a checked named function, test, nested block, counted loop, ordinary while loop or top-level script. `using` remains a contextual keyword: existing variables and functions named `using` continue to work.

## Scope, moves and evaluation order

- Each successful declaration consumes an owned result or moves in an existing owner. It cannot consume a borrowed parameter. Only a typed scalar array or flat record qualifies; scalar expressions, including inferred scalars, are rejected.
- At the normal end of the declaration's lexical block, managed locals are released in reverse declaration order. A return from a nested block or loop releases the live managed locals of the exited scopes in reverse order. A loop body manages its own new owners on every iteration.
- The return expression is evaluated **once, before any generated releases**. This also covers a return that constructs an owned array by mapping over a managed input, and ordinary scalar expressions calling functions with borrowed inputs.
- Directly returning the managed local (for example, `^values;`) **transfers** that owner to the caller. It is not released by the callee; all other live managed locals are. The caller must then move, release or itself manage the returned owner.
- Rebinding a managed local and explicitly calling `f` on it are errors. Array/record element mutation and ordinary checked borrows are supported. Moving a managed owner elsewhere (rather than directly out through the return) would invalidate a generated release and is rejected by the existing whole-program ownership analysis. Exclusive-writer borrow rules remain in effect.
- Ordinary owner declarations still require explicit release or transfer, including on early paths; the compiler does not silently manage them. When memory must be freed substantially before the end of a scope, keep an ordinary owner and explicit release or narrow the scope.

For example, a function can return a freshly allocated result while dropping temporary storage:

```text
:names
@1:copy(v:I)I{
 using out:I=map j in l(v):v[j];
 using scratch:=r(i)(l(v));
 ?scratch[0]==0{^out;}
 ^out;
}
using x:=I(3);
x[0]=42;
using y:=copy(x);
!y[0];
```

Both branches transfer `out` and release `scratch`; the script manages both local arrays.

The reference frontend lowers the feature into existing ordinary typed declarations, return temporaries, explicit releases and block control flow. Source with this feature requires `--ownership checked`; packed NRL1 has only the resulting explicit operations, not a new ownership tag, runtime ABI, garbage collector, reference counter or exception unwinder. No new primitive was added to the stage-1 native subset. Fatal execution traps terminate the process; there is no guarantee of running scope cleanup while unwinding such a trap. The existing monotonic buffer-handle count limit is also unchanged: memory released by a buffer does not make its handle ID reusable.

The existing patch and all-root snapshot guards continue to apply. A source patch introducing or retaining lexical owners must pass the complete checked ownership validation.

## Verification and token measurements

o200k_base counts, from actual source and complete whole input plus successful scripted fragment output:

| Fixture | Manual Niral source → `using` source | Complete Niral input+output | Python source | Rust source |
|---|---:|---:|---:|---:|
| Sensor script | 58 → 54 | 323 → 349 | 37 | 68 |
| Modular sensor smoothing | 199 → 186 | 677 → 694 | 154 | 239 |
| Seven-function integer classifier | 284 → 276 | 566 → 588 | 238 | 368 |
| Multi-exit resource pipeline | 199 → 176 | 482 → 489 | 144 | 186 |
| **Total** | **740 → 692** | **2,048 → 2,120** | **573** | **861** |

Source saves 48 tokens (6.5%). The larger multi-exit target saves 23 source tokens (11.6%). Complete model-facing context with the actual new explanation still grows 72 tokens across these small workloads, despite less source. Python complete input/output is 996 and Rust 1,298 under the familiar-language source context. Niral's host-selector payload is counted separately (397 → 403 tokens; Python 360, Rust 365). These measurements do not establish the lowest-token language or actual model token usage; a familiar model does not need as much Niral-specific syntax/API explanation as the current packet.

The classifier leaves earlier explicit frees in place to preserve the short lifetime of large intermediate arrays. Only the final local becomes lexical. Its omitted-caller slice stays at 385 tokens in both versions, since the managed declaration is not shown. The scope-bound feature must not be interpreted as an automatic peak-memory optimization.

### Correctness and actual memory behavior

All four fixtures execute their independently checked baseline/edited outputs in Niral, Python and Rust: 2 sensor script values, 784 modular sensor values, 405 classifier values, and 542 multi-exit values per version. The multi-exit dataset has 31 seeded cases covering empty input, nonpositive cap, in-range and clipped paths, and checks preservation of the original input. Source and packed native outputs match, including all four optimization levels for the standalone sensor and independent resource pipeline. Simple end-of-script cleanup packs to the same explicit AST and produces the same executable as the manual release.

The test suite also constrains real execution to a 128 MiB virtual-address-space limit: 80 per-iteration allocations of roughly 8 MiB succeed with lexical release. The otherwise identical intentionally leaky manual-mode loop traps with an allocation failure. This establishes real release behavior rather than merely observing a plausible final value. An additional test confirms the existing monotonic handle limit remains unchanged after many zero-length managed allocations.

All 492 tests passed. The 46 historical native/packed controls, 16 eight-worker images, two independently validated shaders and native stage-1 compiler were unchanged.

The benchmark uses the same existing Niral resource-heavy source and exact editing tasks where possible, plus an independent multi-exit resource program. Python and Rust are idiomatic reference implementations with no explicit `f` release; raw source counts are distinct from complete Niral model-facing context, which includes its checked ownership and required grammar/API instructions. All reference edits are authored and oracle-checked. No AI model or billed request was used.

Reproduce with the existing toolchains and local tiktoken 0.12.0:

```sh
python3 -m unittest discover -s tests -p test_scoped_cleanup.py
python3 benchmarks/scoped-cleanup/measure.py --baseline PINNED_PARENT --output /tmp/cleanup.json
```

See the [full receipt](../benchmarks/scoped-cleanup/verification.json) for both tokenizer encodings, each source, complete whole/focused/slice reference edit, independent oracle/native artifact hashes and historical controls.
