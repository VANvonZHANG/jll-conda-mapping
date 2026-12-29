# Find candidate providers offline

The [name table](../survey/conda-forge.json) lists 516 JLLs with at least one path match in a sample of 642. A name in the table can supply just one product. Use the [individual results](../survey/results.json) to see the example builds, missing products and exclusions. The [coverage report](../survey/coverage.json) identifies both upstream snapshots and the survey inputs.

```sh
pixi run --locked survey
pixi run --locked survey --jll HarfBuzz_jll
pixi run --locked survey --jll brotli_jll
pixi run --locked survey --jll louvain_jll
pixi run --locked survey --explore
```

The default command and individual lookups recalculate all three views and require byte equality. Use `--write` to regenerate them from the frozen inputs. All modes run offline. No survey result changes [verified inventories](../mappings/v1/coverage.json), approvals or scheduled collection.

## What counted

We removed the final `_jll` and lowercased the name for each of the 1,959 [frozen Julia scans](../discovery/products.json). Exactly 642 UUIDs had that name in the conda-forge main [linux-64 census](conda-census.md). This selection favors packages with similar names. Its success rate cannot be extrapolated to General.

| Search | Single build covers all | Multiple packages cover all | Partial | Total hits |
| --- | ---: | ---: | ---: | ---: |
| Same name | 382 | 0 | 57 | 439 |
| Other names after a miss | 45 | 13 | 19 | 77 |
| Distinct JLLs | 427 | 13 | 76 | 516 |

Of the 126 remaining JLLs, 65 had no accepted hit in the listings checked. Another 46 had only legacy builds at the selected version, 12 lacked usable product declarations and three lacked a target artifact. These last 61 never entered the comparable group of 581.

1. Read the first modern build for each available same-name package at the [highest selected version](conda-census.md#select-builds), including possible prereleases. If products were available and the first build failed to cover them all, check the remaining modern builds at that version. The first pass used 2,013 listings.
2. For just the 142 comparable JLLs with zero same-name hits, use dependencies, split package conventions, product names and manual suggestions to nominate more packages. Dependency hints came from a separate current index and required an identical archive digest. Test all 3,168 listings across 1,129 package names, including 1,155 added in this pass. Historical samples stay separate.
3. Look up each exact relative path, then a library's bare SONAME in the same directory. Ignore directories. Count a product only once per build. The Louvain graph utility and ImageMagick both use `bin/convert`. The Louvain result records this excluded collision.
4. Prefer a complete single build. For alternate packages, search for a set covering every product of **one** Julia variant, allowing at most one build per package name. Try products with few owners first and backtrack when a package choice blocks another product. A split example is a path union. Dependency constraints, file conflicts and co-installability remain unchecked.

Each result lists all candidate names from the applicable pass. The `builds` field gives one reproducible example keyed by the Conda archive SHA-256. Equal-product Julia variants share an `artifacts` map from tag to Julia artifact tree. For example, `libharfbuzz` declares all three HarfBuzz paths as soft links. Their targets, executable bits, ABI and runtime behavior need separate evidence.

## Replay inputs and limits

[Targets](../survey/targets.json) pin Julia UUID, version and source tree. For unresolved scans we checked the fixed source tree's project identity and target artifacts, reading literal product declarations from JLL.toml or wrappers. We omitted an absolute build-time SONAME in Yosys. No upstream code ran. Replay checks the frozen scan identities and original resolved products. It cannot independently recover the supplemental declarations from upstream.

[Listings](../survey/listings.json) retain one row per archive SHA-256 in the [selected records](../census/selection/records.json). The stage records when the listing was first obtained. For each manifest we retained the original entry count and intersected its file and link paths with all frozen and supplemental queries. An empty `paths` object means no retained path. A new query outside this path set needs the original manifests or a fresh collection. Replay verifies the derived results against these projections. It cannot verify the full archive digest or prove completeness of the original reads.

The exploratory command runs the same reverse path lookup against the 1,317 scans outside this cohort. Of those, 624 have usable declarations, 88 have raw hits and 71 have a single build declaring all paths. These are unreviewed leads, excluded from the 516. For example, `Xorg_libX11_jll` finds `xorg-libx11`, while `PHYLIP_jll` hits the unrelated `bin/factor` from coreutils. Even a full path match can hide a different CUDA version or build configuration.

## Should we collect every manifest?

The [channel index](../census/linux-64/source.json) cost 62,821,411 compressed bytes for 844,318 archive records. It gives build identities without per-file ownership. We reused 103 local listings and fetched metadata ranges for 3,065 more. The 10,681 requests returned 171,421,596 application bytes including retries. This excludes HTTP overhead, Julia metadata and the supplementary dependency index. Three manifests needed a retry with a 128 MiB Zstandard window and the same 64 MiB output cap. The normal reader limits are unchanged.

At that sample mean, reading all 77,919 modern archives in the transport-ready selection from scratch would take about 272,000 requests and 4.36 GB of response bodies. This estimate multiplies each measured total by 77,919 / 3,065. The sample is targeted and includes large outliers. The other 30,944 selected legacy archives lack a range reader. The estimate excludes them and older releases outside the selection.

For repeated searches, collect once per distinct archive digest under an explicit budget. Keep full normalized manifests outside Git for future queries, index paths to sets of digests and update only new or changed builds. Remove withdrawn owners from active results. Retain each original snapshot for replay. Use package aliases and dependency edges to prioritize missing manifests. Rank rare paths and shared upstream identities above generic command names. Before proposing reuse, check exact environment constraints, link targets, file hashes when available, required symbols and their versions. Runtime trials require separate authorization.
