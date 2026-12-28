# Rebuild the sample inputs

Run `pixi run --locked collect --verify-archives` from the repository root on Linux x86-64. This requires network access. Compare [inputs.json](inputs.json) with Git to detect changes. CI uses the checked-in metadata and synthetic archives without contacting the upstream registries during tests.

[pins.json](pins.json) lists the two input sets independently. The initial build selection follows the [Wflow.jl lockfile](https://github.com/Deltares/Wflow.jl/blob/556d70a190715cfc7acd91ea2fba04fdc57617a1/pixi.lock) and adds a [zstd reference build](https://github.com/VANvonZHANG/rgv/blob/e781f74cbc684b8e618d8e752bc23d09c9191798/docs/reuse-records.md). The sample covers selected builds only.

## Julia sources

The collector reads `jll/<initial>/<name>/Package.toml` and `Versions.toml` at the pinned [General](https://github.com/JuliaRegistries/General) commit. It compares the registered source tree with the tree of the pinned [JuliaBinaryWrappers](https://github.com/JuliaBinaryWrappers) commit.

The reader selects one glibc artifact from `Artifacts.toml`. Additional selectors stay unresolved. The reader prefers `JLL.toml` format 1.0 and otherwise reads literal product declarations in generated wrappers. It never executes Julia. The wrapper reader covers the sampled macro syntax only.

## Conda sources

For each filename, the collector checks the [conda-forge release index](https://api.anaconda.org/release/conda-forge/zstd/1.5.7) and verifies the archive against the pinned SHA-256. The index provides dependencies. It can change independently of the archive.

The collector reads `info/paths.json` and checks archive headers for links and execute permissions in memory. It never extracts or runs payloads. The snapshot stores file metadata, including paths for builds with no matches. A package with no owned files has an empty inventory.

Original code uses the [MIT license](../LICENSE). Upstream terms apply to the source metadata.

## Replay and read the candidates

After Pixi installs the locked environment, run `pixi run --locked generate` from the repository root. The generator reads [inputs.json](inputs.json) offline and validates [candidates.json](candidates.json) against the [candidate schema](../schema/candidates-v1.json). Run `pixi run --locked test` to compare the output with the tracked sample in a clean checkout.

Each record describes one JLL version. A provider owns at least one matching file. The matcher first tries the declared relative path. For libraries it also tries the declared SONAME in the same directory. The `via` field identifies the match. The matcher follows relative links within one build and checks execute permissions for commands.

`complete` means one build has a file match for every declared product. A SONAME filename match does not prove that the binary exports the expected symbols. A partial provider lists missing products. An unknown record explains why the sample has no candidate.

- The sampled `harfbuzz` package owns no files. Only `libharfbuzz` supplies all three HarfBuzz libraries.
- Bzip2 declares `lib/libbz2.so.1.0.9`. The matched `lib/libbz2.so.1.0` link points to `libbz2.so.1.0.8`.
- HDF5 needs additional selectors, including MPI. The collector leaves the artifact unresolved.
- Both zstd builds match the files for `Zstd_jll 1.5.7+2`. In a [separate interface comparison](https://github.com/VANvonZHANG/rgv/blob/e781f74cbc684b8e618d8e752bc23d09c9191798/docs/reuse-records.md), `1.5.7 hb78ec9c_7` provided the native exports. The `1.6.0 h5c3369b_0` build lacked `ZSTD_copyCCtx` and `ZSTD_copyDCtx` for that baseline. This generator does not run that comparison or approve either build.
