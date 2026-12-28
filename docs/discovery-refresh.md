# Reconcile a discovery revision

Run `pixi run --locked discovery-refresh` to verify every [shard](../discovery/index.json), compare the complete file set with fresh output and replay [coverage](../discovery/coverage.json) offline. Use the same list of `--batch DIR` options for generation and replay. The default input is the [finished pilot batch](manifest-batches.md).

```sh
pixi run --locked discovery-refresh --stage ../first
pixi run --locked discovery-refresh --previous ../first --stage ../second
pixi run --locked discovery-refresh --replay ../second
```

A repeated run reused 16 successful manifests. The 16 unsupported outcomes came directly from the batch. All four populated shards, pinned products and the two summary files were byte-identical. Reuse depends on an unchanged URL, size, digest and reader version. Rebuild the path index from current pins only. Retire observations for disappeared pins even if the old path still matches.

If an old build leaves the selection, label it unselected. To identify actual removals, revocations, replacements or absence, add `--index FILE` with the compressed response that matches the current selection. Check every supplied current pin against that response. Without it, selection changes alone cannot prove a withdrawal. The local change summary stays outside the stable output.

Keep the units separate. The census counts listed variants. The selection counts exact archives. The batch contains 16 listings and 16 unsupported pins, leaving 108,831 usable identities outside this batch. General matches count products and candidate archive owners. Project counts cover five locks, six environments and 482 external JLL rows, including 118 unchecked rows. Their verified inventories are independent of the new declarations. This workflow does not change the scheduled job, v1 mappings or signed decisions.

Staging freezes product paths and source trees from the current General scan. Replay uses those pinned queries even if the scheduled scan advances. At the original General revision it also checks the queries against the live scan. Use the providers command for the latest General instead. Keep private work outside all snapshot directories.
