# Contributing to Cicada

Cicada is an experimental language and compiler. Contributions are most useful when they improve the correctness, portability, reliability, understandable source, or general code generation of the existing language.

## Get a working checkout

Use Python 3.12+ on x86-64 Linux for the broadest native regression coverage. The direct compiler itself uses the standard library. From the repository root:

```sh
python3 cicada.py run examples/hello.cicada --ownership checked
python3 -m unittest discover -s tests
```

For extended tests, install local development dependencies:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

Optional toolchains: a C compiler, stable Rust (including `as_chunks_mut`), Go, Node with WebAssembly support, and Vulkan/SPIR-V tools and validation layers. On Ubuntu, the optional Vulkan components are provided by `glslang-tools spirv-tools libvulkan-dev mesa-vulkan-drivers vulkan-validationlayers`. With those installed and a suitable Vulkan driver, set `NIRAL_TEST_VULKAN_VALIDATION=1` for validation-layer tests. A software GPU driver is sufficient for those checks; no physical GPU is required. The public tokenizer may download its public vocabulary on first use; the core compiler does not access the network. Optional tests that cannot find their required tools must report that explicitly.

### Useful focused tests

```sh
python3 -m unittest discover -s tests -p test_optimizer.py
python3 -m unittest discover -s tests -p test_bounded_reciprocals.py
python3 -m unittest discover -s tests -p test_wasm_backend.py
python3 examples/browser-animation/build.py
python3 bootstrap/verify_stage1.py
```

If you change the browser demo's Cicada source or host, regenerate both its Wasm and offline HTML from the provided build script. For an optional actual-browser check, install Playwright and Chromium separately and run `node benchmarks/wasm/verify-browser.cjs` according to [the Wasm guide](docs/wasm.md).

## Reporting issues and submitting changes

- Give a minimal source or packed program, compiler version, target and exact command. Include expected and observed output or trap. Do not attach private source, credentials, or data you cannot share.
- For a compiler optimization, test behavior before speed. Compare exact same-source/packed semantics across relevant optimization levels, including overflow, signed zero, bounds checks and traps where applicable. Include an independent example, not just the motivating benchmark.
- For a language change, document the grammar, ambiguity and ownership/evaluation rules; preserve existing wire and source compatibility or explicitly discuss migration.
- For changes to AI edit tooling, measure complete source/context and patch replay. Source token counts do not establish model correctness or real provider billing.
- For performance, record compiler options, source, input hashes, timed scope, CPU or GPU, exact expected results, and multiple interleaved runs. Do not generalize a narrow benchmark into language-wide superiority. See [the public reproduction guide](docs/benchmark-repro.md).
- Avoid committing generated caches, ad hoc executables, downloaded benchmark fixtures or unreviewed dependencies. The shipped Stage 1 binary, demonstration Wasm/HTML, packed demo and synthetic rendered preview are intentional, reproducible artifacts.

Keep changes focused, and explain implementation tradeoffs. A failing regression test is an excellent starting point. The public repository contains the first reviewed source snapshot, not the preceding private Git history.

## License

Contribute code you have the right to share under the project's [MIT License](LICENSE). Preserve applicable third-party notices; do not copy external source or assets with incompatible terms.
