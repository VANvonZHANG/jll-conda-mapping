# Count Conda builds before reading their files

The [G1 report](../census/linux-64/report.json) covers the complete [conda-forge main index for linux-64](https://conda.anaconda.org/conda-forge/linux-64/repodata.json.zst) observed on 2026-12-28. It excludes `noarch`, other labels and other channels. The [scheduled refresh](refresh.md) still selects a sample. Its inventory counts and the [project comparison](comparison.md) have different denominators.

## Reproduce the counts

Run from the repository root with the locked Pixi environment.

```sh
pixi run --locked conda-census
```

This offline check reads only [the source record](../census/linux-64/source.json), [counts by release](../census/linux-64/releases.json) and the report. It recalculates totals, checks the per-format partitions and compares canonical bytes and hashes. CI runs the same command. This detects drift between the files. It cannot reconstruct individual filenames or authenticate the upstream response.

For a fresh observation, choose a new destination. Each collection requests one compressed index. It never follows a redirect or requests a package.

```sh
pixi run --locked conda-census --collect ../new-census
pixi run --locked conda-census --replay ../new-census
```

To require the exact response behind this report, use the following command.

```sh
pixi run --locked conda-census --collect ../same-census --expect-sha256 ddc50b5a8dcc8ffb082535f27e05774fe9be9e8d2937001516ca57b9af1e275d
```

The URL changes over time. A different response fails the pinned check before staging. Recount a new revision separately. The source record binds both the compressed bytes and the expanded JSON. The reader limits these to 128 MiB and 1 GiB, respectively. It streams the expanded JSON, checks the subdirectory and filenames, and rejects incomplete documents, duplicate keys and unsupported layouts. Only the normalized metadata reaches the destination.

## What counts once

| Unit | Identity within this subdirectory | Count |
| --- | --- | ---: |
| Name | Package name | 14,491 |
| Release | Name and literal version string | 168,364 |
| Variant | Release and build string | 844,318 |
| Listed archive | Variant and format | 844,318 |

The reader uses both [repodata tables](https://conda.org/learn/ceps/cep-0015/). It reads `packages.conda` for modern archives and `packages` for legacy archives. Each version in the release table has three counts in the order given by `columns` in the source record. For example, `[2, 1, 1]` means two modern-only variants, one legacy-only variant and one available in both formats. That makes four variants and five archives. This observation has zero dual-format variants.

| Format | Listed | Removed filenames | Revoked rows | Missing size or SHA-256 |
| --- | ---: | ---: | ---: | ---: |
| .conda | 525,352 | 1,363 | 0 | 0 |
| .tar.bz2 | 318,966 | 1,716 | 0 | 0 |

Count each distinct filename in `removed` once. Exclude matching archive rows before checking revocation. None of the 3,079 removed filenames overlapped a row here. Do not subtract them again. The reader excludes rows with `revoked: true` or a dependency on `package_has_been_revoked`. These are [channel metadata changes](https://github.com/conda-forge/conda-forge-repodata-patches-feedstock/blob/main/recipe/README.md), separate from signed mapping decisions. Absence alone cannot establish a withdrawal.

An absent size or SHA-256 counts as incomplete. Keep that row in the census and exclude it from later pinned reads until resolved. A malformed value stops collection. Known archive bytes sum listed sizes, including both encodings where present. Those bytes were never requested.

## Collection cost and limits

For the [earlier G1 revision](https://github.com/VANvonZHANG/jll-conda-mapping/tree/7d7c6c9/census/linux-64), the compressed index was 62,814,689 bytes and expanded to 487,837,118 bytes. Three local Pixi runs against that digest took 74.07, 73.69 and 67.07 seconds from launch through staging. Peak resident memory reached 346,156 KiB across the three observations on Linux. All three produced identical files. These observations describe index collection only. They cannot predict the cost of fetching manifests or GitHub Actions billing.

Those three files totaled 3,097,627 bytes. Compressing each Git blob with its header at zlib level 1 gives an estimated 735,795 bytes before packing and delta compression.


## Select builds

Run `pixi run --locked select-builds` offline. For a new revision, run `pixi run --locked select-builds --collect ../next`. This generates both directories in one pass. Use `--index FILE --expect-sha256 SHA256` during collection to reuse a pinned compressed response. Keep the raw index outside Git.

For each name, keep every spelling tied at the greatest version under the locked Rattler comparator. Prereleases participate. Report unparseable versions separately. Retain every build string and prefer the modern encoding when both exist. The [selection report](../census/selection/report.json) covers 14,493 latest release spellings and 108,621 variants. Of the 538 distinct project pins, 132 are noarch and three use another channel. All 403 in scope matched filename, size and SHA-256. Of those, 246 add archives outside the preferred set. Even a legacy pin keeps its exact encoding.

The [records](../census/selection/records.json) map each relevant filename to its SHA-256, size and timestamp in milliseconds, or to an explicit absence, removal or revocation. A changed digest or size cannot satisfy a lock. Offline replay reconciles latest variant counts and binds the records to the census and project locks. It checks internal consistency. Confirm provenance independently by replaying the matching upstream response.

Of 108,867 selected archives, four have names the transport rejects. The remaining 108,863 have usable identities, including legacy formats without a range reader. Selection requests zero packages and establishes no file ownership or approvals.
