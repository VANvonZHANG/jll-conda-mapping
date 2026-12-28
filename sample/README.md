# Rebuild the sample inputs

Run `pixi run --locked collect` from the repository root on Linux x86-64. This requires network access. Compare [inputs.json](inputs.json) with Git to detect changes. CI uses the checked-in metadata and synthetic archives without contacting the upstream registries during tests.

[pins.json](pins.json) lists the two input sets independently. The initial build selection follows the [Wflow.jl lockfile](https://github.com/Deltares/Wflow.jl/blob/556d70a190715cfc7acd91ea2fba04fdc57617a1/pixi.lock) and adds a [zstd reference build](https://github.com/VANvonZHANG/rgv/blob/e781f74cbc684b8e618d8e752bc23d09c9191798/docs/reuse-records.md). The sample covers selected builds only.

## Julia sources

The collector reads `jll/<initial>/<name>/Package.toml` and `Versions.toml` at the pinned [General](https://github.com/JuliaRegistries/General) commit. It compares the registered source tree with the tree of the pinned [JuliaBinaryWrappers](https://github.com/JuliaBinaryWrappers) commit.

The reader selects one glibc artifact from `Artifacts.toml`. Additional selectors stay unresolved. The reader prefers `JLL.toml` format 1.0 and otherwise reads literal product declarations in generated wrappers. It never executes Julia. The wrapper reader covers the sampled macro syntax only.

## Conda sources

For each filename, the collector checks the [conda-forge release index](https://api.anaconda.org/release/conda-forge/zstd/1.5.7) and verifies the archive against the pinned SHA-256. The index provides dependencies. It can change independently of the archive.

The collector reads `info/paths.json` and checks archive headers for links and execute permissions in memory. It never extracts or runs payloads. The snapshot stores file metadata, including paths for builds with no matches. A package with no owned files has an empty inventory.

Original code uses the [MIT license](../LICENSE). Upstream terms apply to the source metadata.
