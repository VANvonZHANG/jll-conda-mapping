# jll-conda-mapping

[简体中文](README.zh-CN.md) · [Roadmap](ROADMAP.md) · [Issues](https://github.com/VANvonZHANG/jll-conda-mapping/issues)

Which conda-forge build owns the files a Julia JLL needs? This project maps libraries, commands, and resources to their providers. The first target is Linux x86-64 with glibc.

For example, the [Wflow.jl lockfile](https://github.com/Deltares/Wflow.jl/blob/556d70a190715cfc7acd91ea2fba04fdc57617a1/pixi.lock) includes both `harfbuzz` and `libharfbuzz`. The latter supplies all three libraries in the [HarfBuzz_jll wrapper](https://github.com/JuliaBinaryWrappers/HarfBuzz_jll.jl/blob/cf6e352dd14916a3ae36fe894c38368685bafc77/src/wrappers/x86_64-linux-gnu.jl). A package name search can miss the owner.

## Status and scope

The [first sample](sample/candidates.json) covers six JLLs and seven conda-forge builds. Five JLLs have at least one candidate with complete product coverage. HDF5 remains unresolved because the target lacks variant selectors. Full coverage, daily updates, and compatibility reviews are planned.

## Replay the sample

On Linux x86-64, run these commands from the repository root with Pixi installed.

```sh
pixi run --locked test
pixi run --locked generate
git diff --exit-code -- sample/candidates.json
```

After environment setup, replay uses only [local metadata](sample/inputs.json). A clean checkout produces no diff. See the [collection instructions](sample/README.md) to refresh inputs online and the [JSON Schema](schema/candidates-v1.json) for field definitions.

## Interpret a match

A candidate identifies a possible provider. Even complete file coverage leaves interface and runtime compatibility open. Consumers must check the exact builds, applicable evidence, approvals, and local environment before reuse. This project does not install software or change environments.

The planned public interface is static JSON on GitHub. Read the name index and exact records at the same Git commit, or keep that revision offline. Reading JSON requires no Julia, Python, or Pixi. Contributors use Pixi to run the Python generator.

## Sources and license

[Julia General](https://github.com/JuliaRegistries/General) identifies JLL versions and source trees. [JuliaBinaryWrappers](https://github.com/JuliaBinaryWrappers) provides artifact and product declarations. [conda-forge](https://conda.anaconda.org/conda-forge/linux-64/) supplies build metadata and file inventories.

The [MIT license](LICENSE) covers original code. Generated records cite their sources. Upstream terms continue to apply to third-party material. We retain metadata only. Routine scans never run upstream package code or build scripts.

Use English for issues, pull requests, code, and commits. Update both languages when changing the README or roadmap.
