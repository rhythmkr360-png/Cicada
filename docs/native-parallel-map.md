# Scoped parallel integer map on Linux x86-64

Use `x21(kernelID, out, count, seed, workers)` when many output cells can be computed independently. It returns `count` **after** every cell has been written, in index order in the buffer; the order in which workers execute cells is unspecified. This is a native, synchronous operation. Repeated multiworker calls [reuse a sleeping worker pool](native-worker-pool.md); this is not an asynchronous task API or unrestricted shared-memory threading.

```nr
@7(ii)i=$0+$1
@0()i{
 $0:=x0(32);
 !x21(7,$0,4,10,2);
 !x7($0,24);
 x4($0);^0;
}
```

This program prints `4` and `13`. It allocates four 8-byte cells and requests two participants. Kernel `@7(index, seed)` produces 10, 11, 12 and 13 for the respective cells. Use `python3 niral.py build jobs.nr -O 3 -o jobs` to compile; the resulting program needs no Python, C compiler, linker or assembler to run.

## Contract

- The first argument is a literal **function ID**, not a handle, address, expression or dynamic function pointer. Its signature must be `(ii)i`. Source and packed build, index, call graph and edit-context include the dependency.
- For each index `i` from zero through `count-1`, store the kernel result as a little-endian i64 at byte offset `8*i` in `out`. Extra bytes are left alone. Any kernel side effect other than returning its value would invalidate that equivalence, so effects are rejected by the compiler.
- Call arguments evaluate left to right. Before any work or output write, validate count (0–8,388,608), then workers (1–64), then the live output handle, then its byte capacity (at least `8*count`). Invalid input traps with status 70. The count cap comes from the existing 64 MiB per-buffer limit. An empty map still validates its arguments but spawns nothing.
- A worker and **every helper it calls** may use integers/booleans, local variables, branches, loops, and ordinary scalar arithmetic. Integer division and remainder require a positive literal divisor so neither division by zero nor signed MIN / −1 is possible. The check runs on the original typed code, including unreachable branches. Recursion, float operations, all buffer reads/writes (including reads via a seed that looks like a handle), allocations, resize/free, I/O, printing, exit and nested jobs are rejected.
- The dispatcher validates the buffer once, assigns disjoint contiguous ranges or tiles, and does the stores itself. The callback cannot see or change a raw output pointer or choose which cell to write. The caller cannot resume or free the buffer until every participating worker has finished its map writes. This narrow contract avoids language-level data races without changing Niral's existing integer handles into ownership types.
- The request supplies an upper bound, `min(workers,count)`, including the caller. A single multiworker call uses scoped threads. Further multiworker calls grow a reusable team on demand, with a completion barrier per map. The caller takes work too; resource shortages reduce parallelism, not the requested output. Single-participant and empty calls do not create workers. See [scheduling, shutdown and failure behavior](native-worker-pool.md).
- Native Linux x86-64 with **glibc 2.34 or newer** is the supported configuration for x21 (pthread symbols in libc; tested on glibc 2.41). Build it with the Python-hosted compiler's direct native backend. The C/reference backend, emit-c, direct Windows target, freestanding Linux target and bundled v0.7 stage1 do **not** implement x21. There is no silent serial fallback on an unsupported target. Programs without jobs do not acquire pthread symbols.
- Purity does not guarantee termination or available CPU/stack resources. Workers can loop forever. For an existing read-only input use [x22](parallel-input-map.md); x21 stays purely procedural. Neither offers mutable world access, variable-length output, separate pool handles, general async jobs or a full mesh emitter.

## Original scoped-thread voxel chunk test

These archived timings are for the first x21 implementation. See the [pool comparison](native-worker-pool.md) for current repeated-call behavior.

[Source in Niral](../benchmarks/parallel-chunks/chunks.nr) and [the matching Rust program](../benchmarks/parallel-chunks/chunks.rs) generate a seeded voxel terrain. The 8×2×8 world has 128 chunks of 16³ cells. One output word records occupancy and which of the six neighboring faces are exposed. Adjacent chunk boundaries sample the same world coordinates. This is generation and face classification, **not** vertex/index generation, a complete game, or a GPU renderer.

An independent [Python oracle](../benchmarks/parallel-chunks/bench_chunks.py) checks occupancy of all six neighbors to derive its face mask. It compared **every output word** at serial and 1/2/4/8 workers in both languages: 524,288 words, 237,780 occupied cells and 56,937 exposed unit faces for the large fixture. Bytewise output SHA-256: `c7401eb21d126a691f7d9724c85c82762ca25f10813d70b6ea4d20ed27b05a33`. Every timed run checked its outputs' checksums.

Median elapsed **milliseconds per whole process**, first run / repeat:

| Participants | Niral | Rust |
|---|---:|---:|
| Serial loop | 38.40 / 41.24 | 33.80 / 35.58 |
| 1 (caller only) | 38.66 / 42.75 | 33.85 / 34.91 |
| 2 | 20.33 / 21.88 | 19.04 / 20.25 |
| 4 | 17.60 / 17.78 | 14.92 / 15.44 |
| 8 | 10.78 / 10.59 | 9.21 / 9.37 |

Against its own serial loop, Niral's paired eight-participant speedup was **3.62× / 3.90×**. Rust was faster on this host. For just **64 cells** (64 maps in one process), Niral serial took about **21 / 27 μs per map** versus **194 / 289 μs** with eight participants. Batch small jobs or use one participant; thread creation does not pay for itself at that size.

Both runs used 18 interleaved rounds after two warmups per variant, Niral -O3, rustc 1.100.1 -C opt-level=3 -C target-cpu=x86-64. Each process was constrained on Linux to the first 1/2/4/8 allowed guest-visible core IDs (0 through 7 across the masks); threads share the mask, not individually fixed CPUs. Times include process startup, input, output allocation, generation and a final checksum, not validation image writes. Timings depend on hardware and scheduling and are not a language-wide speed claim. The repeat was collected after tightening frontend acceptance of future AST nodes; the map semantics and emitted worker instructions are unchanged.

Reproduce on Linux with Python and rustc in PATH:

```sh
python3 -m unittest discover -s tests -p test_native_parallel.py
python3 benchmarks/parallel-chunks/bench_chunks.py --rounds 18 --output /tmp/chunks.json
```

[First measurements](../benchmarks/parallel-chunks/results-linux-x64.json), [repeat](../benchmarks/parallel-chunks/results-linux-x64-repeat.json), and [compatibility and bootstrap checks](../benchmarks/parallel-chunks/verification-linux-x64.json). The regression suite also intercepts native pthread calls: an eight-participant map created seven actual non-caller threads and joined all seven. Forced partial and total thread-creation failures produced the same exact bytes.

### Design references

[Rust scoped threads](https://doc.rust-lang.org/std/thread/fn.scope.html) tie workers' lifetime to their parent; [Rayon's nonoverlapping mutable chunks](https://docs.rs/rayon/latest/rayon/slice/trait.ParallelSliceMut.html#method.par_chunks_mut) separate each worker's writes. Niral borrows these constraints, not their implementations: it emits its own dispatcher, uses only literal kernel IDs and does not implement Rust's type system or Rayon's work stealing. POSIX thread creation/failure and joining follow Linux's [pthread_create](https://man7.org/linux/man-pages/man3/pthread_create.3.html) and [pthread_join](https://man7.org/linux/man-pages/man3/pthread_join.3.html) interfaces; [glibc's 2.34 release notes](https://sourceware.org/pipermail/libc-announce/2021/000032.html) explain the libc/pthread integration.
