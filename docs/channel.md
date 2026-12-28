# Rebuild the additional channel inventories

Run `pixi run --locked channel --verify-archives` from the repository root with network access.
Compare [the resulting metadata](../data/builds.json) with Git.

The collector reads the package list in the [pinned Wflow Pixi v7 lockfile](https://github.com/Deltares/Wflow.jl/blob/556d70a190715cfc7acd91ea2fba04fdc57617a1/pixi.lock).
It selects conda-forge `linux-64` archives whose filenames begin with `lib` and end with `.conda`.
The recorded archive size must be below 1,000,000 bytes.
After excluding SHA-256 digests in the [original sample](../sample/inputs.json), it takes the first 24 filenames in lexical order.
The selection favors small library packages and leaves most channel builds unscanned.

For each build, the [archive reader](../mapping/conda.py) checks the channel entry and the archive against the locked digest.
It reads the file manifest, execute bits and link targets in memory.
The command makes one lockfile request and two requests per build before redirects.
A failed check stops the run before the output file changes.
The upstream index can change over time, so offline replay reads the checked-in metadata.

The reader handles the layout of this specific lockfile.
A library prefix affects sampling only. File ownership determines product matches.
