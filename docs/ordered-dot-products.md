# Strict, checked dot products on Linux x86-64

The native compiler recognizes ordinary loops of the form
`acc = acc + get_f64(a, offset_a) * get_f64(b, offset_b)`, including
subtraction. The two handles may alias. Neither the language syntax nor the
representation of the model changes. The optimization is in the Python-hosted
optimizing compiler, not the bootstrap subset.

## How it works

A first non-trapping proof covers both entire contiguous input spans. Accepted
address expressions use wrapping integer variables, literals, addition,
subtraction, negation, and multiplication by constants (or an invariant
product). They must advance by exactly eight bytes per iteration. The loop
condition is a signed ascending strict comparison with an invariant bound.
Separate byte and element counters are supported, including unaligned rows.
No writes except the accumulator and trailing simple induction updates qualify.

An empty loop exits without validating either handle. Positive bounded trip
counts are computed without signed overflow. Each start must be in the live
buffer, and its *remaining* length must cover every whole element without
overflow. Failed speculation returns to the unchanged checked loop, preserving
the first observable error even if the other handle is invalid. Successful
loops keep the two base pointers and running result in registers and process
eight scalar iterations per branch, followed by the exact tail. Every
observable induction variable is restored at loop exit. Allocation, freeing,
resizing, unknown calls, indirect gathers, mutating handles and arbitrary
strides are not part of the fast path.

Each product rounds separately and feeds a single accumulator in original
order. There is no FMA, reassociation, split partial sum, packed arithmetic or
fast-math requirement. This preserves NaN and signed-zero behavior and the
first unmasked FP exception in the tested native environment. Packed multiply
followed by scalar lane extraction was also tried; it did not provide a
consistent win on this CPU and is not shipped. The rule requires Linux x86-64
native `-O3`; freestanding and parallel-map ABI modules are excluded. Use
`--no-ordered-dots` to ablate; `opt-report` exposes `ordered_dot_loops`.

## Small dense CPU inference benchmark

One forward pass: 128 inputs, 64 ReLU hidden units, 8 output logits; 8,704
products and 72 biases per prediction. All implementations use ordinary dense
row-major binary64 loops, the same seeded weights and inputs, and one CPU
thread. No external inference library. The test is a reproducible implementation
of the same topology measured earlier, not a promise about arbitrary models.

For each compiler/size, three passes warm the process, then one pass is timed
with the same monotonic markers. Compilation, process start, weights/input
loading, allocation and output writing are outside the two markers. The runner
compares all 8 or 512 output words with an independent integer oracle after
every measurement. Inputs/weights are signed dyadics; known-sum exact fixtures
do not imply arbitrary neural inference can generally be exact. Separate edge
tests explicitly exercise non-exact operations. Two logical CPUs were pinned
in **separate** runs; these are not parallel numbers.

| Median kernel time | CPU 8: parent → candidate | Rust | C++ | CPU 5: parent → candidate | Rust | C++ |
|---|---:|---:|---:|---:|---:|---:|
| 1 prediction, µs | 28.812 → 5.613 | 5.068 | 5.003 | 28.813 → 5.608 | 5.068 | 4.988 |
| 64 predictions, ms | 2.000 → 0.383 | 0.309 | 0.318 | 2.027 → 0.386 | 0.328 | 0.321 |

32 interleaved rounds per core per size, reverse order in the repeat. Median
paired old/new speedups were **5.14× / 5.15×** for one prediction and
**5.28× / 5.34×** for a batch. These ratios are medians of same-round ratios,
not necessarily the ratios of medians. AMD EPYC 9V74, GCC 14.2.0 and Rust
1.100.1. Both reference languages still led on both sizes. Not a benchmark
of inference accuracy, model training, GPU throughput, LLMs, sparse models,
or the user's phone.

**Reproduce** (Linux x86-64, Python, Rust and a C++ toolchain; substitute two
CPU IDs from your own affinity mask):

```sh
git worktree add --detach ../niral-dot-baseline eb8280be6faaae2453252c42be8a88da82ca8279
python3 benchmarks/neural-inference/bench.py --baseline ../niral-dot-baseline --cpu 8 --rounds 32 --output /tmp/dot-cpu8.json
python3 benchmarks/neural-inference/bench.py --baseline ../niral-dot-baseline --cpu 5 --rounds 32 --reverse --output /tmp/dot-cpu5.json
python3 -m unittest discover -s tests -p 'test_ordered_dots.py' -v
```

[Implementation and raw timings](../benchmarks/neural-inference/) include
every measured sample, compiler flags and full output hashes. The
[regression receipt](../benchmarks/neural-inference/verification.json)
compares complete binaries at the parent, with the change disabled, and with
it enabled: all 42 ablations reproduce the parent; 41 historical default
executables are unchanged, the new dense benchmark changes. Two Vulkan
shaders are byte-identical and still validate. Native stage1 still produces
the shipped 79,227-byte compiler. Runtime/program-level tests also compare
malformed handles, partially fitting rows, inverted bounds, wrapping address
arithmetic, aliases, all short lengths, rounding modes, unmasked exceptions
and raw floating-point edge values against the unmodified execution path.
