# Refresh the mapping

Run from the repository root on Linux x86-64. Choose a new directory under an existing parent.

```sh
pixi run --locked refresh ../next
```

The command resolves General once. It reads the General registry snapshot, channel indexes and [selected declarations](metadata.md). The registry snapshot contains package metadata. Neither the daily run nor the weekly run requests software payloads. Set `GITHUB_TOKEN` for higher GitHub API limits when reading changed Julia trees. Pass `--general-commit` with a full commit ID to pin it.
The channel indexes are live even with this option. For exact offline replay, check out
a mapping revision and use `pixi run --locked views`.

## What changes

- Rebuild the [census](registry.md). Retain its last commit when the selected metadata is identical.
  Reread changed JLL identities and drop removed ones. Keep a historical sample only while
  General still lists its version and source tree without a withdrawal.
- Check the conda-forge package index for each package in the [sample](../sample/README.md)
  and [additional inventories](channel.md). Keep active seed filenames and at most one
  additional verified build per package. A newer declared build can coexist with that inventory. Select the most recent upload on the main label in
  `linux-64` with a `.conda` archive of at most 8,000,000 bytes. Break timestamp ties by filename.
  This bounds the 30 sampled packages to 240 MB of new selections per pass, excluding
  seeds and indexes. The limit applies to declared sizes.
- Refresh dependencies and reuse inventories only for the same URL and digest.
  A missing known file requires confirmation from the release index.
  An inconclusive response stops the run.
- Recompute all candidate matches, counts, lookup tables and detail shards.
  Increment the corresponding reader version when changing how a JLL or Conda archive
  is parsed. Use `--full` to recheck declarations for builds without verified inventories.
  Unchanged Julia trees and active verified inventories stay reusable. A private
  `--cache DIR` can share successful Conda metadata reads across incremental runs.

The `declarations` table in `data/channel.json` holds path types or an unavailable status.
Only verified `builds` feed the v1 views. Missing Julia files stay pending. Rate limits,
inconsistent identities and contradictory listings stop the update. Failed lookups
never trigger an archive download.

## Explicit archive checks

```sh
pixi run --locked refresh ../deep --verify-archives
pixi run --locked verify ../deep --verify-archives
```

The first command allows complete reads for changed sources and new inventories.
Add `--full` to rebuild all selected inputs. The collector checks Conda SHA-256
before inspection. The historical Julia source reader checks Project.toml and trusts
Julia storage for the requested tree. The second command stays offline. Its flag
allows newly collected inventories during replay. The scheduled publisher refuses
new verified inventories, so adding one requires separate review.

The first refresh expanded 31 seed builds to 51 active inventories.
A repeat needed 30 package indexes and zero Conda archives.
The selection leaves most of conda-forge unexamined. A candidate carries no approval.

## Failure and retry

The collector processes responses in memory. It writes only the three generated
metadata inputs under `data/` and their views under `mappings/v1/` in a temporary
directory. It renames that directory into place after generation and validation.
An interruption leaves the checkout and any earlier snapshot intact. Retry the same
command. An identical destination is accepted. A different result needs a fresh directory.

## Daily checks on main

The [workflow](../.github/workflows/refresh.yml) runs at 04:17 UTC each day once it
is on the default branch. Monday through Saturday use incremental collection.
Sunday uses `--full`. A manual run on main can request either mode.

Run `pixi run --locked verify ../next` to check a staged snapshot offline from the
checkout that collected it. The verifier checks release identities, the full set
of scans, inventory types and immutable source and archive records. It rebuilds
the views using the checkout's sample and rules. Each byte must match, including
coverage, references and shard hashes. Unknown files and symlinks stop the check.

The collection job has read access. An unchanged run skips the upload and the
write job. For a change, the jobs transfer only the validated JSON files through
a one-day GitHub Actions artifact. The publisher checks the input digest and
repeats the offline verification from a separate checkout at the triggering commit.
The GitHub `contents: write` permission applies to the repository. The publisher
limits the commit to the three generated inputs and the v1 view paths. It uses
a temporary Git index and takes all other files, including rules, from the base
commit. It cannot add an approval field to the candidate schema.

Concurrent runs share a workflow group. The publisher checks the remote tip and
pushes one fast-forward update. If main advanced or a repository policy rejects
the push, rerun from the current main after resolving the cause. A failed job
cannot leave readers with a partial commit. No upstream packages enter the
artifact or an Actions cache.

## Historical budget before metadata-first collection

One local comparison used [this General revision](https://github.com/JuliaRegistries/General/commit/f0cbb01670d5916391ae57c7fa19b4bd2710b48d)
and the same 51 active builds. Both modes reproduced all 22 metadata files.

| Mode | Logical requests | Response body bytes | Elapsed seconds |
| --- | ---: | ---: | ---: |
| Incremental, unchanged | 31 | 20,822,976 | 22.67 |
| Full | 2,092 | 66,717,105 | 139.16 |

Both read one registry archive and 30 package indexes. The full pass added 1,959
JLL trees, 51 release indexes and 51 Conda archives. The daily job also resolves
the current General commit. The measurements exclude that request, HTTP headers,
redirects, environment setup and the separate publication check. Runner time and
billing were not measured on GitHub.

The 22 generated files totalled 5,714,527 bytes. The first migration changed
21 blobs relative to the phase B snapshot. Their estimated loose Git size was
1,000,567 bytes using the [registry measurement method](registry.md), before
packing or delta compression. Both unchanged reruns added zero Git objects to
the published history.
