# About this public source snapshot

The first public source snapshot of Cicada 0.7 contains the full reviewed compiler, standard-library and package source, examples, tests, benchmark programs, verification evidence, native bootstrap, and browser demo. Earlier private repository commits and development histories are not imported into this repository.

The project's earlier name was Niral. Historical measurements retain the original name, version strings, wire formats, source checksums and recorded outputs. Some historical benchmark receipts refer to baseline revisions or executable hashes that are not available in the new public repository. These are research records, not claims that every old source revision can be fetched here. Direct private-repository links were removed while retaining abbreviated historical revision identities and the actual measured numbers. See [benchmark reproduction](benchmark-repro.md) for rerunning comparisons without the previous repository.

The public source includes benchmark harnesses rather than downloaded external inputs, dependency caches or competitor executables. Source-backed generated artifacts used in verification remain included. See [third-party provenance](../THIRD_PARTY.md). Optional tools must be installed separately; ordinary compiler and local package builds do not invoke an online service.

When interpreting published measurements, distinguish:

- a source token count from full AI context size, actual inference billing or correct-generation success;
- same-source compiler ablation from comparison against a different language or algorithm;
- an end-to-end process timing from isolated compute time;
- software Vulkan or cross-target generation from tests on a physical GPU or Windows machine.

The project is experimental; consult the [current README](../README.md) for the scope and current usage.
