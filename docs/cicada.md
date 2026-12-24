# Cicada and Star Thought: names and compatibility

Cicada is the language previously called Niral. Its optimizing direct native compiler is named **Star Thought**. These are names for the same project and existing compiler implementation, not a separate backend or an automatic performance change. Version 0.7 remains the existing language and compiler version.

From the repository root (Python 3.10+):

```sh
python3 cicada.py --version
python3 cicada.py run examples/hello.cicada --ownership checked
python3 cicada.py build examples/hello.cicada --ownership checked -o hello -O3
./hello
```

The version displays `Cicada 0.7`, and the example prints `16`. The primary CLI help names Star Thought; the existing machine-readable version string, commands, repository/file naming, native bootstrap paths, ABI and supported targets are unchanged.

## Source files and existing projects

- Use `.cicada` for new source files if desired. `.nr` is fully supported and does not need renaming. Both use the same grammar and parser.
- Module declarations in the existing `.nproj` and `.nmod` formats can name either `.cicada` or `.nr` source. The project loader applies the same path, regular-file, symlink, input-size, ownership, and lock verification rules.
- Existing packed `.nb` programs, NRL1 binary bytes, function IDs, ABI, module/package/lock formats (`.nproj`, `.nmod`, `.npkg`, `.nlock`) and standard-library versions remain unchanged. The `.cicada` extension is only a source filename convention; output executables still use their target platform's normal names.
- No existing file needs to be converted. If you choose to rename a project or package source file yourself, update the referring descriptors and, for a modified vendored package, review and regenerate its existing lock normally. The rename does not rewrite any existing package or lock.
- `python3 niral.py` remains a compatibility entry, including its existing version banner and Python module name. Both entry points dispatch to exactly the same compiler implementation. Old scripts and bootstrap binary paths continue to work.
- The existing version-1 AI context labels remain stable, to preserve reproducible context packets. Historical reports, test fixtures, repository paths and binaries may say “Niral” because that was the name under which the measurements and builds took place. The new frontend does not retroactively change those results or claim a new optimization.

Repository naming is managed separately from the language and file formats. Its history, existing benchmark artifacts, and compiler compatibility do not depend on the new repository name.
