# Refresh the mapping

Run from the repository root on Linux x86-64. Choose a new directory under an existing parent.

```sh
pixi run --locked refresh ../next
```

The command resolves General once. Pass `--general-commit` with a full commit ID to pin it.
The channel indexes are live even with this option. For exact offline replay, check out
a mapping revision and use `pixi run --locked views`.

## What changes

- Rebuild the [census](registry.md). Retain its last commit when the selected metadata is identical.
  Reread changed JLL identities and drop removed ones. Keep a historical sample only while
  General still lists its version and source tree without a withdrawal.
- Check the conda-forge package index for each package in the [sample](../sample/README.md)
  and [additional inventories](channel.md). Keep active seed filenames and at most one
  additional build per package. Select the most recent upload on the main label in
  `linux-64` with a `.conda` archive of at most 8,000,000 bytes. Break timestamp ties by filename.
  This bounds the 30 sampled packages to 240 MB of new selections per pass, excluding
  seeds and indexes. The limit applies to declared sizes.
- Refresh dependencies and reuse inventories only for the same URL and digest.
  A missing known file requires confirmation from the release index.
  An inconclusive response stops the run.
- Recompute all candidate matches, counts, lookup tables and detail shards.
  Increment the corresponding reader version when changing how a JLL or Conda archive
  is parsed. Use `--full` to bypass both reuse checks and reread all selected sources.

The first refresh expanded 31 seed builds to 51 active inventories.
A repeat needed 30 package indexes and zero Conda archives.
The selection leaves most of conda-forge unexamined. A candidate carries no approval.

## Failure and retry

The collector keeps upstream packages in memory. It writes only the three generated
metadata inputs under `data/` and their views under `mappings/v1/` in a temporary
directory. It renames that directory into place after generation and validation.
An interruption leaves the checkout and any earlier snapshot intact. Retry the same
command. An identical destination is accepted. A different result needs a fresh directory.
