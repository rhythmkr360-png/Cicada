# What slows down a complete dense training update?

Previously we measured predictions, not training. The first complete CPU training workload shows that the larger cost was accumulating gradients, not computing the forward prediction. On one AMD EPYC 9V74 logical CPU, a 256-record update fell from **7.28–7.46 ms to 1.11–1.12 ms**. The same change also accelerated a heat-equation solver. There is no training-specific language operation.

## What was measured

[train.nr](../benchmarks/training-step/train.nr) trains an ordinary 128-input, 64-ReLU, 8-output dense regression network: two weight matrices and two biases, 8,776 binary64 trainable parameters. It clears gradients, runs the complete forward pass, computes residuals and loss, backpropagates through the output weights and ReLU, accumulates gradients across the batch and updates **all** parameters with plain SGD. The loss is half the sum of squared residuals divided by the number of records. The learning rate is 1/128. The same predetermined synthetic minibatch is used for four consecutive steps; the first three warm the code and change the weights. Seven identical timing markers bracket the six compute phases of the fourth. Allocation, file I/O and process startup are outside the measurement; inference, clearing and the parameter update are **inside**.

Medians in **µs per full step**, 24 interleaved rounds on each of two pinned logical CPUs on the same machine. Ranges are the smaller and larger of the two medians, not confidence intervals. The parent compiler is `aa8a59b851775496740ba8eb37887356d4ac7961`; the same Niral source was built before and after.

| Batch | Niral parent | Niral new | C++ ordinary | Rust ordinary | C++ tiled | Rust tiled | Median paired Niral speedup |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 59.06–59.09 | 6.86–6.87 | 9.08–9.09 | 8.87–8.91 | 5.51–5.52 | 5.84 | 8.60–8.62× |
| 32 | 922.7–939.1 | 125.8–126.2 | 206.9 | 196.5–197.0 | 92.3–92.5 | 95.9–96.6 | 7.31–7.32× |
| 256 | 7281–7458 | 1107–1116 | 1699–1726 | 1604–1636 | 752–765 | 777–787 | 6.58–6.65× |

All 144 paired parent/candidate comparisons favoured the new compiler. The [C++](../benchmarks/training-step/reference.cpp) and [Rust](../benchmarks/training-step/reference.rs) sources have the same batch, layout, parameter values, updates, arithmetic order, outputs and timing boundary. Ordinary sources use optimized contiguous loops, explicit nonalias information in C++ and slices in Rust. Tiled controls manually interleave eight output rows in the forward pass. No fast math, BLAS or ML library. Niral beat the ordinary controls; **both tiled controls still won**. This is a small, warm, single-core f64 workload, not evidence about an arbitrary network, GPU training, multicore updates, automatic differentiation or learned model quality.

For batch 256 on CPU 8, median phase times were:

| Phase, µs | Parent | New |
|---|---:|---:|
| Clear gradients | 10.64 | 1.03 |
| Forward | 455.01 | 449.03 |
| Residual and loss | 6.43 | 6.23 |
| Backpropagate into hidden activations | 473.68 | 112.36 |
| Accumulate weight and bias gradients | 6434.64 | 540.80 |
| Apply SGD update | 22.29 | 1.91 |

The bulk of the win is the weight-gradient accumulation (**about 12× faster**). The forward pass and residual/loss did not materially change. Summing phase medians need not reproduce the median full-step time. The earlier independent-record parallel inference option does not parallelize this training program, which accumulates into shared gradients.

## What the compiler changed

The Linux x86-64 `-O3` backend recognizes an ordinary checked binary64 store whose pure arithmetic expression reads up to three additional contiguous input addresses. It handles one or two constant-step loop counters and invariant scalar operands. It proves a constant progression of eight bytes per iteration at compile time, then checks every input and output span once per even prefix at run time. For a large constant-value fill (at least 16 elements), it verifies the **entire** span and repeats the original 64-bit word with `REP STOSQ`; this does not perform floating arithmetic or canonicalize NaNs.

On the arithmetic path, the destination must start exactly at a source address (same-lane in-place) or be disjoint from it; a shifted overlap takes the original scalar loop. Different input streams may overlap one another. Unaligned spans are supported. SSE2 executes two independent elements per instruction, with two pairs per unrolled iteration. The arithmetic tree of each individual element is unchanged; in particular, an update `a[k] += s*b[k]` remains a multiply and then an add, not a fused operation or a regrouped sum. The final odd element uses the original checked path. Live induction variables are advanced as the source loop requires.

The guard never replaces a source-visible fault with a preflight trap. Empty loops do not inspect buffers; invalid ranges, handle failures, unsupported control flow or an unmasked floating exception use the original execution order. Masked rounding, sticky exception flags, signed zeros, subnormals, NaN payloads and noncanonical alignment have differential tests. The freestanding, Windows, explicit parallel-runtime and shader paths do not opt in. The opt-out is `--no-array-streams`. Training's optimization report shows four eligible arithmetic loops and two fills.

## How correctness was checked

The [independent Python oracle](../benchmarks/training-step/oracle.py) computes each parameter's gradient as a dot product down columns of the minibatch, unlike the benchmark's per-sample outer-product accumulation. Each arithmetic series keeps the same sample order. Each of the six implementations had to match **every byte** of the final 8,776 updated parameters, final 8,776 summed gradients, all four losses, and all 8 × batch final forward scores after three warm updates and a fourth measured update. Twelve central finite differences on a separate five-record input checked nonzero gradients in both matrices and both biases (absolute tolerance 2e-8). For batch 256 the losses went 0.348760 → 0.348253 → 0.347756 → 0.347271; these are losses on the synthetic training data, not an accuracy score.

As a non-network control, [diffusion.nr](../benchmarks/training-step/diffusion.nr) advances 131,072 interior cells of a one-dimensional heat equation with fixed zero endpoints. Its left/centre/right neighbours overlap one another, but the destination buffer is disjoint. Four sweeps fell from 3.12–3.16 ms to about 0.196 ms (15.9–16.0× median paired); all output cells matched a separate integer stencil `(left + 6*centre + right)/8` at every timing run. No Rust or C++ speed comparison is claimed for diffusion.

The [binary verification receipt](../benchmarks/training-step/verification.json) records 44/44 unchanged historical executables, including 16 also checked with the optional eight-worker setting. With the new pass disabled, all historical images and both new programs match the parent. Both integer and floating-point shader images were byte-identical and passed Vulkan 1.1 SPIR-V validation. Native stage1 rebuilt byte-for-byte (79,227 bytes). The Vulkan-enabled regression run passed 330 tests with no skips.

## Reproduce

A Linux x86-64 host, Python 3, a C/C++ toolchain, a Rust compiler with `as_chunks` and SPIR-V Tools are required for the full audit. Select core numbers from your process's allowed affinity mask (these runs used 8 and 5). Set `RUSTC` and `CXX` to choose compilers. These receipts used GCC 14.2 and rustc 1.100.1, baseline x86-64 targets; the exact flags, hashes, per-round nanoseconds, loss histories and finite differences are in the [CPU 8](../benchmarks/training-step/cpu8.json) and [CPU 5](../benchmarks/training-step/cpu5.json) receipts. The [heat-solver receipt](../benchmarks/training-step/diffusion.json) includes its input and output hashes.

```sh
git worktree add --detach ../niral-before-training aa8a59b851775496740ba8eb37887356d4ac7961
python3 benchmarks/training-step/bench.py --baseline ../niral-before-training --cpu 8 --rounds 24 --output /tmp/train8.json
python3 benchmarks/training-step/bench.py --baseline ../niral-before-training --cpu 5 --rounds 24 --reverse --output /tmp/train5.json
python3 benchmarks/training-step/diffusion.py --baseline ../niral-before-training --cpus 8 5 --output /tmp/heat.json
python3 benchmarks/training-step/verify.py --baseline ../niral-before-training --output /tmp/train-verify.json
NIRAL_TEST_VULKAN_VALIDATION=1 python3 -m unittest discover -s tests
```
