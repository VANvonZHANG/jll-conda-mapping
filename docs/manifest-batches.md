# Resume a manifest batch

Run `pixi run --locked manifest-batch` to check the [completed pilot batch](../manifests/report.json) offline. The default scope is the [G3 sample](manifest-pilot.md). To collect a different subset, use `--page N` with a zero-based page of 32 sorted archive digests. The last page may be shorter. Page numbers apply only to one selection.

For a live test, choose a private work directory and a separate, new destination. The first command intentionally stops with a nonzero exit if the request budget runs out.

```sh
pixi run --locked manifest-batch --work ../work --collect ../batch --requests 2
pixi run --locked manifest-batch --work ../work --collect ../batch
pixi run --locked manifest-batch --replay ../batch
```

Each invocation grants at most one serial pilot budget. Existing work files count against 32 MiB. The lock serializes concurrent writers. Checkpoints bind the reader, exact batch and archive. A resumed listing must match its stored checksum. Corruption stops replay. An interruption can repeat work since the last completed checkpoint. Only metadata stays on disk.

The reader retries HTTP 429, 5xx and timeouts at most twice, waiting one then two seconds within the same allowance. Exhausted failures remain explicit. Use a fresh work directory to reconsider completed failures. Legacy formats receive no requests. A rejected range never triggers a full read.

In the pilot, two requests consumed 254 response bytes and left 32 queued. A new manual grant completed 16 nonempty listings and 16 unsupported records with 52 requests and 410,429 response bytes. Repeating reused 32 checkpoints with zero requests. Empty listings, failed attempts and queued work were all zero at completion. The [declarations](../manifests/declarations.json) contain only paths and types. They establish neither link targets nor execute permissions.

Only a finished batch can be staged. An interrupted run leaves the last snapshot alone. Completion refers to this batch alone. Other selected builds remain unchecked.
