# Compare two local libzstd files in Julia

Run `pixi run --locked trial` for the default offline result. It checks the [pinned static evidence](qualification.md) and returns `Unknown`. It does not start Julia. Routine scans never run a workload.

## Replay the recorded comparison

```sh
pixi run --locked trial --recorded
```

On 2026-12-29, Julia 1.12.7 loaded each library in a separate process on Linux x86-64 with glibc 2.36. The trial used a private network namespace without external connectivity, temporary directories and read-only inputs. Both loaded files matched their expected SHA-256 digests. Each library compressed a 384-byte message at level 1, recovered the original bytes and rejected the four bytes `de ad be ef` as an invalid frame.

| Library source | Measured archive body bytes |
| --- | ---: |
| Zstd_jll 1.5.7+2 | 680,429 |
| conda-forge zstd 1.5.7 hb78ec9c_7 | 601,301 |
| Total | 1,281,730 |

The [receipt](../qualification/trial/receipt.json) counts the two successful, unencoded HTTP response bodies during acquisition. It excludes redirects, headers and protocol overhead. The archive hashes and extracted ELF reports matched the [static observations](../qualification/reports.json) before execution. The [trial result](../qualification/trial/result.json) records zero bytes for the local runner. Its provider size comes from the lock. Savings remain unmeasured.

`--recorded` checks the pinned receipt, recomputes the plan from the recorded platform and Julia hashes, the current probe and the static binding, then reconstructs the finding. It requires neither Julia nor the archives. A `recorded_status` of `Verified` applies only to this workload. Offline replay cannot authenticate the original execution or check your installation. It grants no approval. Neither command-line tools nor a project workload ran.

To compare a local Julia distribution and platform with the record without starting Julia, run the following command.

```sh
pixi run --locked trial --julia "$JULIA" --replay qualification/trial/result.json
```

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

Replay checks consistency with the current plan and observations. It cannot authenticate a local report.

## Check a review

To check the latest known revocations, add `--review CACHE POLICY SNAPSHOT APPROVAL` to replay. Use a [trusted review cache](reviews.md). The signed selection, runtime and cited finding digests must match. A revoked, stale, missing or unrelated decision cannot authorize reuse. The current review policy requires all products, so this library-only trial cannot authorize the full JLL. Nothing installs or substitutes a library.

## Exercise the runner without mapped libraries

With a C compiler and Julia, run the following manual check. It builds temporary test libraries and deletes them after the check.

```sh
pixi run --locked python -m tools.check_probe "$JULIA"
```

On Julia 1.12.7 the control reproduced the message and rejected a malformed frame. A second implementation accepted the malformed frame and failed. A missing dependency produced an unknown result.
