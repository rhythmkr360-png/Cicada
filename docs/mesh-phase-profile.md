# Timing where the renderer actually runs

The [same-size no-fill control](mesh-gap-diagnostic.md) showed that some of
the Niral/Rust difference persisted after eliminating pixel writes. This
follow-up puts monotonic-clock markers around the actual operations in the
same checked renderer, instead of using whole-process comparisons to
estimate the individual phases.

## Measured results

Flight Helmet: 94,722 triangles, three 960×600 views. Values are median
milliseconds, Niral / Rust, at default `-O3`. Each run used 32 interleaved
samples after six warmups, on two logical CPUs of the same AMD EPYC 9V74
machine. The paired difference is the median of the same-round Niral time
minus Rust time, not a difference of reported medians.

| Case / phase | [Primary](../benchmarks/real-world/mesh-phases-primary.json) | [Repeat](../benchmarks/real-world/mesh-phases-repeat.json) | Paired Niral gap |
|---|---:|---:|---:|
| Helmet / projection | 1.88 / 1.13 | 1.71 / 0.96 | 0.72–0.76 ms |
| Helmet / triangle pass | 39.14 / 26.68 | 34.08 / 24.77 | 8.74–10.27 ms |
| Helmet / checksum | 3.30 / 2.66 | 3.04 / 2.64 | 0.47–0.84 ms |
| No-fill control / triangle pass | 4.08 / 1.07 | 3.85 / 1.00 | 2.83–2.96 ms |
| Terrain / triangle pass | 13.77 / 11.08 | 13.58 / 10.10 | 2.64–3.10 ms |

The triangle phase includes reading and validating triangle records, raster
setup, coverage, and depth writes when applicable. The no-fill control
retains triangle count and output dimensions, but vertex indices and
branches differ by design. Its timing points to material overhead before
drawing any pixels. It does **not** isolate each of validation, dispatch
and setup or assign the rest of the full-scene gap to pixel writes.

## How the profiler works

The driver writes disposable copies of both sources and a small C clock
library, then times these regions inside the process using
`CLOCK_MONOTONIC`. In this test-only build Niral marker calls lower to the
same clock shim that Rust calls. Normal builds cannot use the shim; neither
production source nor the compiler's standard runtime is changed. Markers
store timestamps in fixed private memory, and the clock library emits them
after the measurements. File I/O, startup and output serialization lie
outside the reported span. Reported timings can still be perturbed by
instrumentation and allocation is partly lazy; the tiny allocation phase
is not a measure of framebuffer memory traffic.

Both instrumented binaries match all 1,728,000 RGB/depth samples per fixture
against unmodified Rust, including the all-zero control output. Every timed
checksum matches. Niral's checked-buffer optimizer counts match between
instrumented and ordinary builds for these sources.

One exact candidate made triangles the outer loop so each face was read and
validated once across all views. The tested helmet run took about 12% more
time in Niral, and Rust also slowed down. This changed framebuffer and
projected-vertex access order, so reduced validation alone did not offset
the tradeoff. A separate compiler-only trial inlined the large rasterizer at
its sole nested-loop call site; it was about 5% slower on both helmet and
terrain. Neither experiment was kept.

```sh
# Obtain the Flight Helmet inputs using benchmarks/real-world/README.md.
taskset -c 0 python3 benchmarks/real-world/profile_mesh.py /tmp/niral-real-input \
  --runs 32 --output /tmp/mesh-phases.json
```

Requires Linux x86-64, Python, GCC (or `CC`), and Rust (or `RUSTC`).
