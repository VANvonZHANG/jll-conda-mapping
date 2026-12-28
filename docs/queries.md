# Read the v1 mappings

Use the same full Git commit for every file. The mapping commit identifies the data. The `format` field identifies the JSON format, `generator` identifies the algorithm, and `general_commit` identifies the Julia registry input.

## Locate a provider

1. Look up a JLL name in [the candidate name table](../mappings/v1/conda-forge.json). It includes partial and historical matches. A missing name means no candidate in these inputs.
2. Find the exact UUIDs in [the index](../mappings/v1/index.json) under `lookup.jll`. For a reverse query, use an archive SHA-256 under `lookup.build` or a relative product path under `lookup.product`. Product paths include declared SONAME alternatives and paths added by [reviewed rules](rules.md). Build lookups use only effective matches. A product can have a requirement without a sampled owner.
3. Use the first hex digit of each UUID to read `mappings/v1/conda-forge/<digit>.json`. Check the bytes against the index's `sha256` entry. This detects inconsistent copies. It cannot authenticate the index itself.
4. Read `entries[uuid].record` for the current selection and `history` for older pins. A lookup returns the entire UUID row. Inspect the exact version and provider before using a reverse hit. The name table combines aliases when names collide.

Each provider lists matched products, paths, immediate link targets where known, missing products and its build identity. A candidate carries no approval. See [the view schema](../schema/views-v1.json), [the record schema](../schema/candidates-v1.json) and [split providers](splits.md).

## Query a pinned export

Run these commands from a clean checkout containing the mappings. The optional Python reader uses the same static files as any other client.

```sh
revision=$(git rev-parse HEAD)
mirror=$(mktemp -d)
mkdir "$mirror/$revision"
git archive "$revision" mappings/v1 | tar -x -C "$mirror/$revision"
pixi run --locked query "$mirror" "$revision" jll HarfBuzz_jll
pixi run --locked query "$mirror" "$revision" product lib/libharfbuzz.so
pixi run --locked query "$mirror" "$revision" build d3190aedc31b449627ba5bdb8423a62fd234623ab99959c0a5a580e4d6ef6420
```

The HarfBuzz query identifies `libharfbuzz` as the owner of three libraries. For an HTTP mirror, replace `"$mirror"` with the base URL above the revision directory. The GitHub base is `https://raw.githubusercontent.com/VANvonZHANG/jll-conda-mapping`. Use a commit already pushed to that repository.

## Interpret coverage

[Coverage](../mappings/v1/coverage.json) counts registered UUIDs once at the [selected recent version](registry.md). The four states partition the registered population.

- `applicable` counts records with a selected Linux x86-64 glibc artifact and resolved products.
- `inapplicable` counts records with no matching platform artifact.
- `pending` includes unresolved selectors, incomplete declarations, fetch failures and packages without an eligible version.
- `unscanned` counts eligible UUIDs outside the scan.

Of the applicable UUIDs, `candidate` counts those with a match and `no_match` counts the rest. Of the candidates, `complete` counts those with at least one full single-build match. `partial_only` counts the remainder. These counts exclude historical records and combinations across builds. The [channel sample](channel.md) covers a small fraction of conda-forge. Historical versions beyond the explicit sample remain unscanned.

## Regenerate the files

Run `pixi run --locked views` offline after environment setup. It uses the committed census, static scan, historical sample, active inventories and candidate rules. Run `pixi run --locked test` to check schemas, references, mirror reads and byte-for-byte replay. Online refreshes are separate operations described in the [registry](registry.md), [sample](../sample/README.md) and [channel](channel.md) guides.
