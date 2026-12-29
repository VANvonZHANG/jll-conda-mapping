# Compare two local libzstd files in Julia

Run `pixi run --locked trial` for the default offline result. It checks the [pinned static evidence](qualification.md) and returns `Unknown`. It does not start Julia. Routine scans never run a workload.

## Review the plan

Use a trusted, disposable Linux x86-64 glibc environment with a local Julia distribution. Set `JULIA` to its actual `bin/julia` executable. Use an unpacked distribution with `lib/libjulia.so` and `lib/julia/sys.so`. Keep the distribution and both inputs read-only throughout a trial.

```sh
pixi run --locked trial --julia "$JULIA"
```

Review the plan digest before execution. The plan binds the Julia executable, libjulia, system image, platform, libc version, runner, caller, input, workload, expected file digests and static comparison. It covers only the Zstd_jll 1.5.7+2 library and conda-forge zstd 1.5.7 hb78ec9c_7. Neither the lockfile's 1.5.7+1 release nor the incompatible 1.6.0 build qualifies.

## Run only with explicit permission

The next command executes native code. Use only trusted files inside an isolated host. The runner starts separate processes with temporary home, project and depot directories. It disables startup files, history, external packages and package downloads. This process configuration does not restrict system calls or network access by loaded code.

Set `NATIVE` and `PROVIDER` to the two existing library files. Set `PLAN` to the reviewed `plan_sha256`. Choose a new private report path.

```sh
pixi run --locked trial --execute --julia "$JULIA" --expect "$PLAN" \
  --native "$NATIVE" --provider "$PROVIDER" > ../trial.json
```

Check the status first. A missing input or file mismatch stops before execution. Replay the recorded stop or the two observations without loading either library.

```sh
pixi run --locked trial --julia "$JULIA" --replay ../trial.json
```

The [caller](../mapping/zstd_probe.jl) hashes the file at the loaded handle's path. It compresses and decompresses a fixed message, then tries an invalid frame. Both arms must reproduce the message and reject the invalid frame. An unusable baseline, missing dependency, unknown identity or mismatched Julia version leaves the comparison unknown. A candidate failure after a valid baseline gives a counterexample.

The runner fetches zero archive bytes. The provider size comes from lock metadata. Neither figure measures savings. Replay checks consistency with the current plan and observations. It cannot authenticate a local report.

## Check a review

To check the latest known revocations, add `--review CACHE POLICY SNAPSHOT APPROVAL` to replay. Use a [trusted review cache](reviews.md). The signed selection, runtime and cited finding digests must match. A revoked, stale, missing or unrelated decision cannot authorize reuse. The current review policy requires all products, so this library-only trial cannot authorize the full JLL. Nothing installs or substitutes a library.

## Exercise the runner without mapped libraries

With a C compiler and Julia, run the following manual check. It builds temporary test libraries and deletes them after the check.

```sh
pixi run --locked python -m tools.check_probe "$JULIA"
```

On Julia 1.12.7 the control reproduced the message and rejected a malformed frame. A second implementation accepted the malformed frame and failed. A missing dependency produced an unknown result. No mapped library or project workload has a runtime result in this revision.
