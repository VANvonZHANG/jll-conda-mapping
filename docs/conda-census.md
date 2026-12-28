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
pixi run --locked conda-census --collect ../same-census --expect-sha256 49fcb0027818df5f9c7df0d6136f5fe6bdf1a356b5fa2664ff249e5b7d7ee7eb
```

The URL changes over time. A different response fails the pinned check before staging. Recount a new revision separately. The source record binds both the compressed bytes and the expanded JSON. The reader limits these to 128 MiB and 1 GiB, respectively. It streams the expanded JSON, checks the subdirectory and filenames, and rejects incomplete documents, duplicate keys and unsupported layouts. Only the normalized metadata reaches the destination.

## What counts once

| Unit | Identity within this subdirectory | Count |
| --- | --- | ---: |
| Name | Package name | 14,491 |
| Release | Name and literal version string | 168,360 |
| Variant | Release and build string | 844,300 |
| Listed archive | Variant and format | 844,300 |

The reader uses both [repodata tables](https://conda.org/learn/ceps/cep-0015/). It reads `packages.conda` for modern archives and `packages` for legacy archives. Each version in the release table has three counts in the order given by `columns` in the source record. For example, `[2, 1, 1]` means two modern-only variants, one legacy-only variant and one available in both formats. That makes four variants and five archives. This observation has zero dual-format variants.

| Format | Listed | Removed filenames | Revoked rows | Missing size or SHA-256 |
| --- | ---: | ---: | ---: | ---: |
| .conda | 525,334 | 1,363 | 0 | 0 |
| .tar.bz2 | 318,966 | 1,716 | 0 | 0 |

Count each distinct filename in `removed` once. Exclude matching archive rows before checking revocation. None of the 3,079 removed filenames overlapped a row here. Do not subtract them again. The reader excludes rows with `revoked: true` or a dependency on `package_has_been_revoked`. These are [channel metadata changes](https://github.com/conda-forge/conda-forge-repodata-patches-feedstock/blob/main/recipe/README.md), separate from signed mapping decisions. Absence alone cannot establish a withdrawal.

An absent size or SHA-256 counts as incomplete. Keep that row in the census and exclude it from later pinned reads until resolved. A malformed value stops collection. Known archive bytes sum listed sizes, including both encodings where present. Those bytes were never requested.

## Collection cost and limits

The compressed index was 62,814,689 bytes and expanded to 487,837,118 bytes. Three local Pixi runs against that digest took 74.07, 73.69 and 67.07 seconds from launch through staging. Peak resident memory reached 346,156 KiB across the three observations on Linux. All three produced identical files. These observations describe index collection only. They cannot predict the cost of fetching manifests or GitHub Actions billing.

The three files total 3,097,627 bytes. Compressing each Git blob with its header at zlib level 1 gives an estimated 735,795 bytes before packing and delta compression. The raw index and archive identities stay out of Git. A later selection must read matching source bytes for exact digests and sizes.

G1 read zero file manifests. Neither a package name nor a build count proves file ownership, binary compatibility, runtime behavior or approval. The [next steps](../ROADMAP.md) select recent variants and exact locks, then measure a limited pilot before any wider scan.
