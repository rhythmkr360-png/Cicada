# Reusing native workers for repeated x21 maps

**No new syntax or compiler flag.** Repeated `x21` calls with more than one effective participant now share a process-local worker pool on Linux x86-64/glibc. Empty and single-participant maps use no pool. The first multiworker map still uses scoped threads, so a program that calls it only once does not start an idle team.

The [i64 input map x22](parallel-input-map.md) and [compact u32 map x23](compact-input-map.md) use this same team as x21. The [x21 contract and sample](native-parallel-map.md) are unchanged: the kernel is a statically checked pure integer function, each output word is assigned exactly once, and the caller sees all writes before the map returns. A completion barrier replaces per-call thread joins on a reused team. This is not a public thread handle, async API, or permission for kernels to use shared mutable buffers.

## Scheduling and lifetime

- On the second qualifying map, provision at most `min(count,workers)-1` helpers; the caller is the remaining participant. Later calls can grow the team up to the same 63-helper bound. Smaller calls wake only the helpers they use. Idle helpers stay parked until needed or until the process exits.
- Each helper has a private wake semaphore, a completion semaphore and one stable descriptor. The dispatcher fills descriptors before posting work, computes some cells itself, and waits for **one completion from each dispatched helper**. Workers clear their descriptor's output pointer before posting completion. Maps may switch output handles, grow or release an earlier buffer, change kernels and change worker counts.
- Small maps use contiguous, near-equal ranges. If there are at least two actual participants and at least 1,024 cells per participant, all participants claim disjoint tiles from an atomic cursor. Tile width is `ceil(count / (16 * actual_participants))`. One atomic operation claims a tile, not a cell. In comparison with one large static range per worker, early finishers can process the next unclaimed tile. This is a bounded scheduling heuristic, not Rayon's deque-based work stealing.
- A parked worker calls blocking `sem_wait`, not a polling loop. An interrupted wait retries. Semaphore initialization or pthread creation can run short: unfinished initialization is rolled back, and the available team plus caller processes the **entire** range. A later request can retry growth. If the shutdown callback cannot be registered, the runtime does not retain workers.
- On normal return, explicit `x14` or an ordinary checked-input trap, the registered exit handler signals all retained threads, joins them, then destroys their semaphores. An unexpected synchronization error fails the process with status 70 instead of returning a buffer that may still be in use. It uses `_Exit` on that unrecoverable path to avoid recursive exit handling or joining the failing worker itself. Abrupt external termination is not a graceful shutdown.
- The pool uses bounded zero-initialized storage only in job-enabled executables. It is for the existing single submitting Niral thread, not concurrent foreign callers. There is no task cancellation, user-visible affinity policy, or persistent CPU reservation. Worker stacks are supplied by pthreads. The bundled stage1, C, Windows and freestanding paths still do not implement x21. Normal native executables need no Python or C tooling to run.

## Did pooling help?

Two 16-round runs compared the **same voxel generator** built by the previous and current Niral compilers with Rust scoped threads and a reusable Rust team. Each form computed the same checked fixtures. All times below are medians (first run / repeat). **Steady** starts after the first two maps; it excludes full-process startup, full-output checksum and shutdown. The raw reports include these in a separate whole-process measure.

| 524,288 cells (128 16³ chunks) | Prior Niral scoped, ms | Niral pool, ms | Rust pool, ms |
|---|---:|---:|---:|
| 1 participant | 38.16 / 34.12 | 37.45 / 34.79 | 31.11 / 30.43 |
| 2 | 19.03 / 19.14 | 18.64 / 17.85 | 16.28 / 15.54 |
| 4 | 15.52 / 12.70 | 12.24 / 11.58 | 9.93 / 10.08 |
| 8 | 8.42 / 8.24 | **7.67 / 7.16** | **6.80 / 6.65** |

The eight-worker steady speedup over the prior Niral implementation was **1.13× / 1.20×** using within-round ratios. Rust was faster on this terrain. The first cold eight-worker map, which still uses scoped threads, took **8.61 / 8.53 ms** in the new compiler versus **8.64 / 8.46 ms** before. The second map, including provisioning, took **8.70 / 8.54 ms**. One participant never enters the pool; it did not show a repeatable gain or loss.

| Smaller map, eight participants | Prior Niral scoped, μs | Niral pool, μs | Rust pool, μs |
|---|---:|---:|---:|
| 64 cells, 128 steady maps | 183 / 230 | **52 / 56** | 55 / 56 |
| 4,096 cells (one chunk), 32 steady maps | 319 / 296 | **217 / 221** | 184 / 195 |

Pooling helps repeated small calls versus repeated thread creation; it does not make parallel work free. For 64 cells, **one participant took about 7 μs**, still less than eight pooled participants. For a single 16³ chunk, four pooled participants were faster than eight on this host. A static-only [pilot](../benchmarks/parallel-chunks/pool/static-pilot.json) improved tiny calls but slowed the large eight-worker steady case from 8.17 to 11.48 ms; that is why the shipped large-map path uses dynamic tiles.

### Oracle, timings and references

The harness runs identical seeded terrain and face rules in Niral and Rust. An [independent occupancy oracle](../benchmarks/parallel-chunks/bench_chunks.py) checks every final eight-byte cell for every mode/worker count, not just a picture or total face count. The six-map large fixture's final frame has **236,692 occupied cells and 56,638 exposed faces**, SHA-256 `12d90b515b95598d46edff645fc90371f9446b2a59f87590a279c5d3597819c8`. Each timed invocation additionally verifies an intermediate sampled-cell recurrence and final full-frame checksum. This measures generation and exposed-face classification, not mesh vertices, rendering, or game FPS.

The two runs each used two warmups then 16 interleaved, seeded-order rounds per case. The prior and current Niral compilers both used -O3; rustc 1.100.1 used -C opt-level=3 -C codegen-units=1 -C target-cpu=x86-64. Each child inherited a 1/2/4/8-core affinity mask; no individual thread was pinned. A benchmark-only clock records the same four `fflush(NULL)` markers inside each process so startup, first map, provisioning and steady maps can be distinguished. The launcher records whole-process wall time separately. Rust's pooled variant also uses bounded mailboxes and the same large-map tile threshold/size. Its tile locks express safe mutable slices, and each claimed tile has just one writer per map. Timing changes with the OS scheduler and workload.

Reproduce from this checkout on Linux x86-64/glibc (Python, rustc and a C compiler for timing/observation only):

```sh
python3 -m unittest discover -s tests -p test_native_pool.py
python3 benchmarks/parallel-chunks/pool/bench_pool.py \
  --baseline /path/to/checkout-at-eae88d0 --rounds 16 --output /tmp/pool.json
```

[Raw timings: first](../benchmarks/parallel-chunks/pool/primary.json), [repeat](../benchmarks/parallel-chunks/pool/repeat.json), [thread/failure audits and binary identity](../benchmarks/parallel-chunks/pool/verification.json). All 169 compiler tests passed. A 12-map schedule that varied its worker count created seven ephemeral threads for the first map and seven persistent helpers total, not seven for every call; all 14 were joined. Tests cover sleep, interrupted waits, partial semaphore/thread creation, resizing or replacing buffers, and normal/trap/explicit-exit cleanup. Eight preexisting non-job executables were byte-for-byte identical to the previous compiler, and the 79,227-byte native bootstrap rebuilt identically.

Design references: [Rayon's reusable thread-pool builder](https://docs.rs/rayon-core/latest/rayon_core/struct.ThreadPoolBuilder.html), Rust [scoped threads](https://doc.rust-lang.org/std/thread/fn.scope.html) and [bounded sync channels](https://doc.rust-lang.org/std/sync/mpsc/fn.sync_channel.html) for the comparison; Linux/glibc [sem_init](https://man7.org/linux/man-pages/man3/sem_init.3.html), [sem_wait](https://man7.org/linux/man-pages/man3/sem_wait.3.html), [sem_destroy](https://man7.org/linux/man-pages/man3/sem_destroy.3.html) and [on_exit](https://man7.org/linux/man-pages/man3/on_exit.3.html) for the native implementation. Nothing in this benchmark establishes a faster language overall.
