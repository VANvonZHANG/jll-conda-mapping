# jll-conda-mapping

[简体中文](README.zh-CN.md) · [Roadmap](ROADMAP.md) · [Issues](https://github.com/VANvonZHANG/jll-conda-mapping/issues)

Which conda-forge build owns the files a Julia JLL needs? This project maps libraries, commands, and resources to their providers. The first target is Linux x86-64 with glibc.

For example, the [Wflow.jl lockfile](https://github.com/Deltares/Wflow.jl/blob/556d70a190715cfc7acd91ea2fba04fdc57617a1/pixi.lock) includes both `harfbuzz` and `libharfbuzz`. The latter supplies all three libraries in the [HarfBuzz_jll wrapper](https://github.com/JuliaBinaryWrappers/HarfBuzz_jll.jl/blob/cf6e352dd14916a3ae36fe894c38368685bafc77/src/wrappers/x86_64-linux-gnu.jl). A package name search can miss the owner.

## Status and scope

Start with the [name table](mappings/v1/conda-forge.json), [exact index](mappings/v1/index.json) and [coverage report](mappings/v1/coverage.json). The [query guide](docs/queries.md) explains JLL, build and product lookups at a pinned revision.

The [offline survey](docs/survey.md) found [516 candidate JLLs](survey/conda-forge.json) among 642 with a same-name Conda package. A single build declares all paths for 427, multiple packages together cover 13 and 76 have partial matches. Check [individual results](survey/results.json) with `pixi run --locked survey --jll HarfBuzz_jll`. These path matches carry no compatibility or reuse approval.

The [online refresh](docs/refresh.md) checks the latest stable release of each JLL in General and looks for new builds of [sampled packages](docs/channel.md). Coverage counts current releases separately from historical examples. Most channel builds and older JLL versions remain unscanned. [Manual rules](docs/rules.md) preserve the automatic finding and the reason for each change. The [maintenance workflow](.github/workflows/refresh.yml) checks daily and rechecks new Conda listings weekly. Only verified changes produce a commit.

[Compatibility evidence](docs/evidence.md) covers exact releases, builds and product combinations. Runtime evidence also identifies the Julia build, environment, caller and workload. Passing a check confers no approval. Replay the [Zstd and Libiconv comparisons](docs/qualification.md) offline.

[Signed review inventories](docs/reviews.md) track approvals and revocations separately. This revision has no official reviewer keys or approvals. Known revocations still apply when reading older mapping commits.

The [project report](projects/report.json) covers six Linux environments at [five pinned revisions](projects/pins.json). It lists callers, product paths, file owners and unresolved variants. Shared artifact trees count once. No project workloads ran and savings remain unmeasured. See the [replay guide](docs/projects.md).

Use [`pixi run --locked metadata SHA256`](docs/metadata.md) online to list paths declared by one pinned `.conda` build. The command requests only the archive directory and metadata. It leaves link targets, execute permissions and the archive digest unchecked. Routine refreshes and project scans use metadata. Request full reads explicitly with `--verify-archives`. Only verified inventories contribute to v1 file coverage.

The [metadata comparison](docs/comparison.md) found all 162 first-path ownership records selected by the verified project report. Of 538 locked builds, 55 still lack a listing. No project ran.

The [Conda census](docs/conda-census.md) counts 844,318 listed archives in conda-forge’s main `linux-64` index. The [selection](docs/conda-census.md#select-builds) narrows this to 108,867 archives without reading package manifests. The verified file inventory still covers the sampled builds.

[Discovery](docs/discovery-refresh.md) has read 16 modern manifests from a 32-archive batch. The [historical batch](docs/historical-batches.md) adds four older manifests separately. The 20 legacy archives across both batches received no requests. [Query owners](docs/providers.md) offline. The scheduled scope and approvals are unchanged.

The [manifest campaign](docs/campaign.md) read all 65 priority builds. With the pilot, they identify paths for 94 of 4,947 products across 32 JLLs in the frozen General scan. One build declares all requested products for each of 25 JLLs. The other seven have partial matches. Runtime compatibility and approval remain unchecked.

[Exact comparisons](docs/qualification.md#check-project-demand-against-measured-pairs) cover 67 requested libraries. All 299 project and environment observations lack a static report for the exact combination.

In one [isolated Julia trial](docs/trial.md), both the Zstd_jll 1.5.7+2 and conda-forge zstd 1.5.7 hb78ec9c_7 libraries recovered the same message and rejected a malformed frame. The project lock uses 1.5.7+1, which remains untested. Replay the record offline with `--recorded`. Running another trial requires explicit permission.

## Replay the mappings

On Linux x86-64, run these commands from the repository root with Pixi, GNU readelf and a C compiler installed.

```sh
pixi run --locked test
pixi run --locked generate
pixi run --locked views
pixi run --locked qualify
pixi run --locked projects
pixi run --locked compare-projects
pixi run --locked conda-census
pixi run --locked manifest-batch --replay priority
pixi run --locked campaign
pixi run --locked coverage
pixi run --locked survey
pixi run --locked exact
pixi run --locked trial
pixi run --locked trial --recorded
git diff --exit-code -- sample/candidates.json mappings/v1
```

After environment setup, replay uses only local metadata. A clean checkout produces no diff. The [registry scan](docs/registry.md), [original sample](sample/README.md) and [additional inventories](docs/channel.md) have separate online refresh commands.

## Interpret a match

A candidate identifies a possible provider. Even complete file coverage leaves interface and runtime compatibility open. Consumers must check the exact builds, applicable evidence, approvals, and local environment before reuse. This project does not install software or change environments.

The public interface is static JSON on GitHub. Read the name index and exact records at the same Git commit, or keep that revision offline. Reading JSON requires no Julia, Python, or Pixi. Contributors use Pixi to run the Python generator.

## Sources and license

[Julia General](https://github.com/JuliaRegistries/General) identifies JLL versions and source trees. [JuliaBinaryWrappers](https://github.com/JuliaBinaryWrappers) provides artifact and product declarations. [conda-forge](https://conda.anaconda.org/conda-forge/linux-64/) supplies build metadata and file inventories.

The [MIT license](LICENSE) covers original code. Generated records cite their sources. Upstream terms continue to apply to third-party material. We retain metadata only. Routine scans never run upstream package code or build scripts.

Use English for issues, pull requests, code, and commits. Update both languages when changing the README or roadmap.
