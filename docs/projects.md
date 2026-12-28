# Replay the project locks

Run `pixi run --locked projects` from the repository root. The command replays [the metadata](../projects/inputs.json) offline and checks the [report](../projects/report.json) byte for byte. CI runs the same check. This snapshot stays independent of the daily channel scan.

## What the report counts

Each row pairs one external JLL in a Julia manifest with one Linux x86-64 Pixi environment that locks Julia. Ribasim has two such environments. Its 139 external JLLs enter the total twice. Across five manifests, 343 external JLL entries produce 482 comparisons. The 71 entries without a source tree appear separately under `without_source_tree`. The report excludes PyPI packages and other platforms.

A candidate has at least one product match. Complete coverage requires all declared products. A partial row lists the missing products. A resolved declaration with no match has coverage `none`. An unchecked row gives the reason the static reader could not choose an artifact or read its products.

For each match, follow the chain from the declared path or SONAME to its final target. Look up each owner digest in `providers` for the locked archive URL. The input build table also gives the version, build string, channel and digest. Only files in the same environment can complete the chain. Ambiguous paths appear under `conflicting_paths` and cannot supply a match. Executable products need the execute bit.

## Results for the pinned revisions

| Project and environment | Candidates | Complete | Partial | No match | Unchecked |
| --- | ---: | ---: | ---: | ---: | ---: |
| [ComPWA/report](https://github.com/ComPWA/report/tree/dbc13139acd27f3ef3f45cf275314bb8d27014ad) · `default` | 13 | 10 | 3 | 11 | 5 |
| [Ribasim](https://github.com/Deltares/Ribasim/tree/10908cd3d53f2373ee00ab58b6b7ea548ba5820a) · `default` | 6 | 3 | 3 | 95 | 38 |
| [Ribasim](https://github.com/Deltares/Ribasim/tree/10908cd3d53f2373ee00ab58b6b7ea548ba5820a) · `wflow-coupled` | 6 | 3 | 3 | 95 | 38 |
| [Wflow.jl](https://github.com/Deltares/Wflow.jl/tree/556d70a190715cfc7acd91ea2fba04fdc57617a1) · `default` | 31 | 26 | 5 | 38 | 18 |
| [amplitude-serialization](https://github.com/RUB-EP1/amplitude-serialization/tree/59676369a5e7d8913261172d713734f09ac8a20a) · `default` | 6 | 4 | 2 | 60 | 14 |
| [WaveFE](https://github.com/gabrielantao/WaveFE/tree/8c51bd3a472dfa834cc9d5bb584b825105ac2b6a) · `default` | 3 | 1 | 2 | 0 | 5 |
| **Total** | 65 | 47 | 18 | 299 | 118 |

The 47 complete rows refer to 29 distinct artifact trees. Their compressed archives total 41,461,942 bytes. All 29 sizes were available.

## Findings to check

- Wflow.jl locks both `harfbuzz` and `libharfbuzz`. The latter provides all three HarfBuzz libraries.
- Wflow.jl, Ribasim and amplitude-serialization share the same `Libuuid_jll 2.42.4+0` and direct caller `Fontconfig_jll 2.18.4+0`. Their default environments lock `libuuid 2.42.4 hcfc3c73_1`. Ribasim's `wflow-coupled` environment locks `hcfc3c73_0`. Caller identities come from direct dependency declarations. They do not establish which functions a workload calls.
- Both HDF5 versions require additional platform selectors including MPI. WaveFE's Conda build says `nompi`, which cannot select a Julia variant.
- The amplitude-serialization lock contains `Zstd_jll 1.5.7+1`. The [qualification example](qualification.md) uses a different source tree at `+2`.

No signed inventory or workload results enter this static check. Zero confirmed approvals and zero confirmed usable combinations leave every row unchecked on both dimensions. Consult [signed reviews](reviews.md) and [scoped evidence](evidence.md) before any reuse decision.

The candidate byte total uses the HTTP Content-Length for the first declared Julia release archive of each fully covered artifact tree. Count a tree once per environment and once globally. Missing or conflicting lengths go in `unknown_size_trees` and contribute no bytes. The archive digest comes from the declaration. A header does not verify its contents. The report cannot tell whether an artifact would be downloaded, was already cached or would save any space. Measured savings stay null.

## Collect fresh metadata

Choose a fresh destination and a private metadata cache outside the checkout.

```sh
pixi run --locked projects --collect ../fresh --cache ../listing-cache
pixi run --locked discovery 3373195b17beba7ccc1c82f00db9859e82f74c6b ../fresh/declarations.json --environment Deltares/Wflow.jl default
```

The [pins](../projects/pins.json) identify each public Git commit and Git blob IDs for Project.toml, Manifest.toml and pixi.lock. The collector verifies all three before parsing. It reuses JLL declarations only for the same name, UUID, version and tree. For other trees it reads [individual files](metadata.md). It stages the pins, lock identities and JLL results in `identities.json`, and path types or unchecked reasons in `declarations.json`. The discovery command compares supplied declarations against the checked-in environment. A missing listing cannot establish absence.

## Rebuild the verified baseline

```sh
pixi run --locked projects --collect ../verified --verify-archives
diff -u projects/report.json ../verified/report.json
```

This explicit operation reads about 2.1 GB of Conda archives into memory in batches. It checks locked sizes and SHA-256 digests before inspecting files from conda-forge and julia-forge, including noarch packages. It reads JLL source archives from Julia storage, checks project identities and requests size headers from GitHub releases. A failed archive check stops collection before staging. It retains only metadata and paths reachable from product declarations. No upstream software is installed or run.
