# Find possible file owners

Run `pixi run --locked providers` to compare the [manifest batch](manifest-batches.md) with General and replay the [five projects](comparison.md) offline. Query by JLL declaration with `--jll HarfBuzz_jll` or `--jll Xorg_libXrender_jll`. Repeat `--batch DIR` to combine finished batches from one selection. Conflicting observations abort the query.

The General lookup indexes every declared file path by archive digest and searches both product paths and SONAME alternatives. For 1,959 JLLs with 4,947 products, the initial batch found two products with two distinct candidate owners. The other 16 archives in that batch remain unchecked because their format is unsupported. An empty query means no recorded hit in this scope. It cannot establish absence from the channel.

Project results use their own JLL source trees, locks and observations. The Wflow default lock points all three HarfBuzz libraries to `libharfbuzz`. Inspect `owners` for exact archive identities. A path declaration cannot resolve a link target or prove an executable bit. Only verified inventories in the same environment can complete a chain. Keep collisions visible even if the archived variants could never be installed together.

Across 482 project rows the two methods share 162 product matches. The 121 additional declaration matches include alternate paths and unresolved chains. See the [comparison](comparison.md) for units. This command makes no changes to verified coverage, review decisions or runtime status.
