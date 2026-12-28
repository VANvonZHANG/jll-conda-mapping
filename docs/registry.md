# Reproduce the General scan

Use the locked Pixi environment on Linux x86-64. Run commands from the repository root. Use [refresh](refresh.md) for routine metadata reads. This historical reproduction explicitly requests full JLL source archives. Tests use local metadata.

1. Run `pixi run --locked census`. This reads the [General revision](../data/general.json) in memory and writes [the census](../data/general.json). Each registered name ending in `_jll` has one row per UUID. The registry path locates its version table.
2. To estimate costs first, run `pixi run --locked scan --verify-archives --limit 24 --output pilot.json`. This selects the first 24 eligible UUIDs in lexical order.
3. Run `pixi run --locked scan --verify-archives` to regenerate [the scan](../data/scans.json). Inspect any fetch failures before committing. Leave out the pilot file.
4. Run `pixi run --locked test`. Check that the selected UUIDs, versions and source trees agree with the census.

## Version policy

Take one release per UUID. Select the highest non-yanked stable `major.minor.patch` version and compare an optional numeric `+build` as a fourth integer. Treat an absent build as zero. Keep packages without an eligible release in the census. The [sample pins](../sample/inputs.json) supply historical versions separately. They never replace the latest selection.

## What the scan establishes

The scanner requests each selected source tree by UUID and General tree ID from Julia storage. It checks the project name, UUID and version. It trusts the server for the source tree contents and does not recompute Git tree hashes. A package URL and a wrapper commit identify different kinds of sources.

Only static metadata and literal product declarations are read in memory. The scanner never extracts package files to disk or executes Julia. It checks the artifact tree against the selected JLL.toml build when available. For older wrappers it reads supported JLLWrappers declarations. Missing platform files, undecided selectors, unsupported declarations and failed downloads retain distinct reasons where available.

## Resource accounting

The commands print logical request counts, successful response body bytes, elapsed seconds, output bytes, estimated Git blob size and failed reads. The Git estimate compresses the blob header and JSON with zlib level 1. Tree objects, pack deltas, network headers and retries outside the reader are excluded. Elapsed time includes download, parsing and writing. It excludes Pixi setup.

The initial local census needed one download of 12,671,591 bytes. The 24-tree pilot made 24 requests with zero fetch failures. It read 120,570 bytes and wrote 16,607 JSON bytes, about 3,501 bytes as a loose Git blob. Thirteen packages yielded product declarations. Eleven stayed unresolved. The pilot took 2.87 seconds with six workers on a shared host. This single observation estimates the work for a bounded run. It does not predict throughput or GitHub Actions billing. No paid cloud runner ran the scan.

The first registry pass attempted all 1,959 eligible trees with no failed requests. It downloaded 29,443,469 bytes in 204.54 seconds. A follow-up read of 150 unresolved trees added support for platform-independent declarations and older literal path arrays. It downloaded another 587,521 bytes and resolved 86 more packages. The remaining unknowns stay visible in the snapshot.
