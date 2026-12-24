# Checked ownership of typed arrays and flat records

Use the reference compiler's **opt-in** `--ownership checked` to reject a class of lifetime mistakes before it writes or runs a program. No new source syntax, packed tags, runtime checks, GC or automatic release are needed. The default `--ownership manual` retains Niral 0.7's original aliasing and explicit-release semantics.

```sh
python3 niral.py check examples/typed-particles.nr --ownership checked
python3 niral.py run examples/owned-meter.nr --ownership checked
python3 niral.py pack examples/owned-meter.nr --ownership checked -o /tmp/meter.nb
python3 niral.py build /tmp/meter.nb --ownership checked -o /tmp/meter
```

### What the compiler checks

* **One owning slot.** A constructor such as `I(4)`, or a function returning an aggregate, produces one owner. A declaration or assignment from an owning slot moves it: after `$1:=$0;`, only `$1` may be used. A moved or released slot can be assigned a new owner. A live owner cannot be overwritten (including self-assignment).
* **Explicit release or transfer.** On every ordinary return and at the end of a lexical block, each local owner must have been released with a standalone `f(value);`, moved to an outer slot, or returned. `^$1;` transfers ownership of a local; returning a fresh constructor or forwarding a fresh call result also works. An ignored owned result is an error, not an implicit drop. A temporary may be returned or released directly; bind it before borrowing it for indexing, length or an argument.
* **Borrowed arguments.** An aggregate parameter borrows its caller's storage for this invocation. The callee may read it, write its scalar elements/fields or pass it down to another checked function, but may not move, rebind, return or release the parameter itself. There are no long-lived local loans, stored loans or returned references to caller-owned data. There is no consuming parameter mode in this version.
* **Shared readers, one writer.** The checker discovers which parameters can write through themselves, directly or via nested and mutually recursive calls. Multiple read-only parameters may refer to the same array. If any occurrence writes, passing that same array more than once to that call is rejected. Writes to two *different* arrays are fine. Scalar arguments finish evaluation before the callee borrows its aggregate arguments; scalar expressions cannot move or drop caller storage.
* **Branches and loops.** Paths reaching a join must agree on which outer slots hold owners. They need not contain the same allocation. An arm that returns need not match the surviving arm, but must satisfy its own exit checks. A loop must reestablish its input ownership state before its next iteration; it might run zero times. An object allocated each iteration must not leak from the iteration. Constant conditions are not used to exempt code.
* **Whole linked program.** Checks run on all source/packed definitions, linked `--lib` inputs and test functions, before either backend erases aggregate types. Manual code is not silently trusted as a library. Raw string/integer buffer handles and all `xN` operations except scalar `x10()` (argument count) are deliberately excluded in this mode. Otherwise e.g. `x4(1)` could invalidate an owner even in a different function. Use manual mode for low-level libraries, I/O or native parallel-map kernels today.

### Example

```nr
@1(II)i=$0[0]+$1[0]
@2(I)i{$0[0]=7;^0;}
@0()i{
 $0:=I(1);$1:=$0;     # $1 now owns it
 @2($1);                # one writer borrows it
 !@1($1,$1);            # two readers, prints 14
 f($1);^0;              # single release on this path
}
```

Changing the final release to `f($0);` is a compile-time error: `$0` has been moved. Removing the release is also an error: `$1` is still live at return. An example with no cleanup on one branch is rejected, not silently repaired.

The [meter example](../examples/owned-meter.nr) moves a newly returned array of cumulative meter readings, calculates interval deltas in place under an exclusive loan, then uses two shared loans to calculate their sum of squares. Its output is 0, 7, 10, 13 and 318. The earlier [particle simulation](../examples/typed-particles.nr) also passes without modifying its source.

### Boundaries and build policy

Checked ownership is a **frontend validation policy**, not a new file format or a guarantee made by a `.nb` file. Use the flag in every checked build/test/patch job. A checked patch revalidates proposed definitions and leaves the original bytes untouched on rejection. The Python API is `Checker(functions).check(ownership='checked')` on the complete set of linked functions; emitters alone do not opt in. A closed checked program needs no extra runtime instructions for ownership.

This is narrower than Rust: no general pointer or slice lifetimes, escaping shared references, concurrency/FFI model, destructors or unwinding. It does not guarantee termination, eliminate bounds or out-of-memory traps, or reclaim an owner if execution aborts. The underlying runtime still has its existing per-process handle/allocation limits. The native stage1 compiler still lacks aggregate support. No speedup, broad memory-safety equivalence or change to the legacy/default language is claimed.

### Reproduce the checks

Run `python3 -m unittest discover -s tests -p test_checked_ownership.py -v` for the ownership regression suite. Its two-slot allocation ledger agrees with the compiler on all 585 instruction sequences of length 0–3 over eight operations, on both text and packed inputs (39 accepted, 546 rejected). Separate cases cover branches, loop back edges, early returns, recursive call graphs, temporary leaks, mixed libraries and atomic patch rejection. This is bounded evidence, not a formal proof.

The [compatibility receipt](../benchmarks/checked-ownership/verification.json) checks 46 historical default native images and packed ASTs, 16 additional eight-worker images, both validated SPIR-V shaders, and the self-rebuilt native stage1 against the previous revision. Both example programs also match their previous compiled images and exact output at all four native build levels and on the reference C backend. To reproduce, run:

```sh
python3 benchmarks/checked-ownership/verify.py --baseline ../niral-9807a3e --output /tmp/ownership-verification.json
```
