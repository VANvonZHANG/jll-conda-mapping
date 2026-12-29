# Find candidate providers for products missing from the pilot

From the repository root, replay the [first priority batch](../priority/report.json) and look up one JLL across both batches.

```sh
pixi run --locked manifest-batch --replay priority
pixi run --locked providers --batch manifests --batch priority --jll HarfBuzz_jll
```

Read the General and project results separately. The General lookup uses the current scan. Project rows use their own locks. The priority report uses the [frozen product queries](../discovery/products.json) so a later General refresh cannot change the measured gain.

## Choose a page

The reader takes provider names from [project path matches](comparison.md) for JLL and product pairs missing from the [pilot](../manifests/report.json). These names only guide selection. A new build must declare a matching path or SONAME alternative to count.

Of 43 provider names, 34 have at least one recent modern build outside both the project locks and the pilot. This leaves 65 distinct archive digests. The reader orders builds within each name by newest timestamp first, with missing dates last and digest as the tie breaker. It takes one build per name in alphabetical order before taking a second. The three pages contain 32, 32 and one build.

To collect one page, choose a private work directory and a fresh destination outside the repository. This command makes live range requests.

```sh
pixi run --locked manifest-batch --priority 0 --work ../private --collect ../new-batch
pixi run --locked manifest-batch --replay ../new-batch
```

Use either `--priority N` or the [ordinary digest page](manifest-batches.md) option `--page N`. Each invocation gets at most one [pilot budget](manifest-pilot.md). An interruption leaves the unfinished batch in the private work directory. To resume, repeat the collection command with the same work directory. Record each invocation's counters separately. To check completed work without network access, add `--requests 0`.

## Count new products

Each page measures additional pairs of JLL UUID and product name relative to the same pilot. A second matching path or build does not add another product. Different pages may match the same product. To compute their union, pass each directory once to `providers` or `discovery-refresh` with repeated `--batch` options. Keep historical results separate.

The [page zero report](../priority/report.json) adds 90 distinct product matches to the two in the pilot. Together the two batches identify paths for 92 of 4,947 products across 30 JLLs. This targeted sample cannot estimate coverage across the channel. A path declaration does not establish a valid link target, executable permission, binary compatibility or approval.

One cold collection read all 32 listings with 103 range requests, 576,399 response body bytes and 116,073 bytes of private work files. There were no retries, failures or cache hits. The transfer count excludes headers, protocol overhead and the earlier index fetch. A second invocation reused all 32 checkpoints with zero requests and reproduced both files byte for byte. The offline check verifies the declarations and product counts. It does not repeat the network measurement.
