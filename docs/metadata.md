# Inspect a pinned Conda file list

Run the command from the repository root with network access. Supply one full SHA-256 key from the `builds` table in [the project snapshot](../projects/inputs.json). The following key selects the `libharfbuzz` build in Wflow.jl.

```sh
pixi run --locked metadata d3190aedc31b449627ba5bdb8423a62fd234623ab99959c0a5a580e4d6ef6420
```

The command prints JSON to standard output. It leaves the snapshot and published mappings unchanged.

| Exit | Result | Meaning |
| --- | --- | --- |
| 0 | `declared` | `paths` maps declared paths to their entry types. An empty listing is possible. |
| 1 | `unchecked` | `reason` explains why the reader could not establish a listing. There is no `paths` field. |
| 2 | Usage error | Supply a digest that matches a valid locked build. |

Look for `lib/libharfbuzz.so` in `paths`. Its type is `softlink`. The [file manifest](https://conda.org/learn/ceps/cep-0034/) does not establish the link target or the executable bit. The digest in `expected_build` identifies the archive from the lock. Partial reads cannot verify that digest. The result contributes no verified file coverage, binary compatibility, runtime evidence or approval.

## What the command reads

A [modern Conda archive](https://conda.org/learn/ceps/cep-0035/) separates the compressed metadata from the package payload. The reader asks for the ZIP footer, central directory and the member containing `info/paths.json`. The reader accepts standard three-member ZIPs with stored entries and no archive comment. A directory with ZIP64 size fields takes an extra request to check the field layout. The compressed metadata member is limited to 8 MiB, its decompressed tar to 64 MiB and the manifest to 16 MiB. The ZIP decoder reads only the returned data. If the server ignores ranges or the archive has an unsupported layout, the command reports an unchecked result. The reader declines redirects. Legacy `.tar.bz2` archives require no request to classify as unsupported.

`requests` counts range requests. `body_bytes` counts response body bytes read by the application. This excludes HTTP headers, TLS overhead and any unread data sent by a server that ignores a range. Neither field measures end-user savings.

This command is opt-in. [Project collection](projects.md) and [scheduled refresh](refresh.md) still use complete archives for verified file inventories. The [roadmap](../ROADMAP.md) tracks the change to routine scans.

## Reuse a listing

Append `--cache DIR` to the command to share a local metadata directory on Linux. Choose a private directory outside the checkout. The default uses no cache. A successful second read reports `cache_hit: true` with zero requests and response bytes. The expected archive digest still comes from the lock.

The reader stores only the pinned identity, path types, reader version and record checksum. It serializes concurrent misses for the same digest, then replaces the record atomically. Unchecked results are retried. An empty listing can be reused. A changed identity, corrupt entry or new reader version causes a fresh lookup. The checksum detects damage. It cannot authenticate the writer or verify the archive.

## Read a pinned Julia declaration

Pass a JLL source tree from the [project snapshot](../projects/inputs.json). This example checks the Libuuid release locked by Wflow.jl.

```sh
pixi run --locked julia-metadata 9e887184f306b28dbfcff88cefbb0ec80f1aa9e0
```

The reader checks the exact Git tree in JuliaBinaryWrappers. It retrieves individual files from the release tag and checks their sizes and Git blob IDs against that tree. If a tagged file returns HTTP 404, it requests that individual blob by its pinned ID. It checks the package identity in Project.toml, selects the artifact in Artifacts.toml and reads JLL.toml or the applicable wrapper. It never runs a wrapper. For a release size it requests headers only.

The result includes the pinned JLL and the file IDs read. Unresolved selectors such as MPI remain in `jll.unresolved`. If the tree, tag or file identity cannot be established, the command returns a reason and exits with status 1. There is no source archive fallback. An optional `GITHUB_TOKEN` applies only to GitHub API requests.

## Compare declared and verified paths offline

Supply a JSON object keyed by the archive SHA-256. Each value has either a `paths` object with manifest path types or a `reason` string for an unchecked build. This example queries HarfBuzz in Wflow.jl.

```sh
pixi run --locked discovery 3373195b17beba7ccc1c82f00db9859e82f74c6b declarations.json --environment Deltares/Wflow.jl default
```

The [discovery report](../schema/discovery-v1.json) keeps each possible owner and flags overlaps. A library can match both its path and SONAME. Link targets and execute permissions stay null. The environment option restricts the search to locked builds, flags missing declarations and compares against the separate verified project inventory. Omit it to query all supplied declarations with unknown verified coverage.

An empty result cannot rule out a provider in an unchecked build. The comparison leaves binary checks, runtime evidence, approval and the published v1 views untouched.
