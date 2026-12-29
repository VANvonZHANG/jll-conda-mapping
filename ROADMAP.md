# Roadmap

[简体中文](ROADMAP.zh-CN.md) · [Overview](README.md)

Phase H expanded manifest coverage and tested one library pair. The [project checks](docs/projects.md) preserve the original locks for five projects. No project workload has run and no reuse has been approved.

## A. First replay

Reproduce the same JSON for fixed inputs. Distinguish matches, misses, and unknown variants.

- [A1+A2 · #1](https://github.com/VANvonZHANG/jll-conda-mapping/issues/1) Define the candidate format and run schema tests with Pixi
- [A3+A4 · #2](https://github.com/VANvonZHANG/jll-conda-mapping/issues/2) Read pinned JLL requirements and conda-forge file ownership
- [A5+A6 · #3](https://github.com/VANvonZHANG/jll-conda-mapping/issues/3) Generate and replay the first product matches

## B. Coverage

Report registered and applicable JLLs, candidates, full file coverage, and pending work. Disclose unscanned versions and measure the cost of a full scan.

- [B1+B2 · #4](https://github.com/VANvonZHANG/jll-conda-mapping/issues/4) Enumerate registered JLLs and parse declaration variants
- [B3+B4 · #5](https://github.com/VANvonZHANG/jll-conda-mapping/issues/5) Index product owners and represent split providers
- [B5+B6 · #6](https://github.com/VANvonZHANG/jll-conda-mapping/issues/6) Publish both JSON views and report coverage

## C. Maintenance

Discover new builds daily. Retry interrupted runs without duplicates. Keep the last complete result on failure and skip unchanged commits.

- [C1+C6 · #7](https://github.com/VANvonZHANG/jll-conda-mapping/issues/7) Recompute changes and recover interrupted updates
- [C3 · #8](https://github.com/VANvonZHANG/jll-conda-mapping/issues/8) Apply scoped TOML corrections with provenance
- [C2+C4+C5 · #9](https://github.com/VANvonZHANG/jll-conda-mapping/issues/9) Check daily and commit consistent changes only

## D. Compatibility evidence

Trace each approval to [scoped evidence](docs/evidence.md) and [interface and dependency checks](docs/qualification.md). Preserve failures and apply [known revocations](docs/reviews.md) even when reading older data.

- [D1+D4 · #10](https://github.com/VANvonZHANG/jll-conda-mapping/issues/10) Record scoped evidence and counterexamples
- [D2+D3 · #11](https://github.com/VANvonZHANG/jll-conda-mapping/issues/11) Check interfaces and dependencies against prior evidence
- [D5+D6 · #12](https://github.com/VANvonZHANG/jll-conda-mapping/issues/12) Review approvals, verify sources and enforce revocations

## E. Project checks

Keep original locks. Separate candidates, file coverage, approvals, actual usability, and unchecked cases. Report potential archive sizes separately from measured savings.

- [E · #13](https://github.com/VANvonZHANG/jll-conda-mapping/issues/13) Replay public lockfiles and report actual coverage

## F. Read metadata first

[Routine scans](docs/refresh.md) use metadata and record unavailable listings. Full archive checks require an explicit request. A declared path alone cannot establish a link target, execute permissions or archive integrity.

[Replay the comparison](docs/comparison.md) to check transfer counts and ownership across the six environments.

- [F1 · #31](https://github.com/VANvonZHANG/jll-conda-mapping/issues/31) Read Conda file lists with bounded HTTP ranges
- [F2 · #32](https://github.com/VANvonZHANG/jll-conda-mapping/issues/32) Reuse file metadata by pinned archive digest
- [F3 · #33](https://github.com/VANvonZHANG/jll-conda-mapping/issues/33) Read pinned Julia declarations selectively
- [F4 · #34](https://github.com/VANvonZHANG/jll-conda-mapping/issues/34) Keep declared paths separate from verified evidence
- [F5 · #35](https://github.com/VANvonZHANG/jll-conda-mapping/issues/35) Use metadata for routine scans and make full reads explicit
- [F6 · #36](https://github.com/VANvonZHANG/jll-conda-mapping/issues/36) Compare metadata coverage and transfer on the five pinned projects

## G. Discover Conda builds across the channel and measure coverage

Start with the complete `linux-64` index on conda-forge's main label. Keep `noarch` outside this denominator. Count names, versions, build variants and archive filenames separately. An index entry tells us which build exists. Only a manifest can tell us which paths it declares.

Select recent variants and historical locks first. Measure the cost of a small sample before scaling up. Reuse phase F's range reader and cache. Report declared owners, verified files and unchecked inputs separately. A candidate cannot grant approval. Keep the current scheduled scope until the budget and incremental replay have been reviewed.

[Replay the G1 census and G2 selection](docs/conda-census.md) offline. [Replay the G3 pilot](docs/manifest-pilot.md). [Resume G4 batches](docs/manifest-batches.md). [Query G5 providers](docs/providers.md). [Reconcile G6 shards](docs/discovery-refresh.md). [Replay the G7 historical batch](docs/historical-batches.md). Wider collection needs a separate decision.

- [G1 · #44](https://github.com/VANvonZHANG/jll-conda-mapping/issues/44) Count the full conda-forge linux-64 index
- [G2 · #45](https://github.com/VANvonZHANG/jll-conda-mapping/issues/45) Select recent variants and exact historical locks
- [G3 · #46](https://github.com/VANvonZHANG/jll-conda-mapping/issues/46) Measure a bounded manifest pilot and set collection budgets
- [G4 · #47](https://github.com/VANvonZHANG/jll-conda-mapping/issues/47) Collect file declarations in resumable batches
- [G5 · #48](https://github.com/VANvonZHANG/jll-conda-mapping/issues/48) Index declared providers by product path and SONAME
- [G6 · #49](https://github.com/VANvonZHANG/jll-conda-mapping/issues/49) Reconcile channel changes and replay coverage offline
- [G7 · #50](https://github.com/VANvonZHANG/jll-conda-mapping/issues/50) Backfill historical variants within the measured budget

## H. Expand manifest coverage and test library reuse

The [G selection](docs/conda-census.md#select-builds) contains 108,867 archives. Four lack usable transport identities. Of the remaining 108,863, 30,944 use the unsupported legacy format. The [pilot](docs/manifest-pilot.md) read 16 modern manifests. Keep historical observations separate.

Start with recent builds that could supply missing products. Use project evidence to order the work. Count a candidate only when its declared path matches a JLL request. Stop at the agreed limits and review the results before expanding the scheduled scan.

- [H1 · #59](https://github.com/VANvonZHANG/jll-conda-mapping/issues/59) Read a bounded batch of recent builds for uncovered JLL products.
- [H2 · #60](https://github.com/VANvonZHANG/jll-conda-mapping/issues/60) Resume across batches and account for the total cost, including interruptions and retries.
- [H3 · #61](https://github.com/VANvonZHANG/jll-conda-mapping/issues/61) Measure candidate coverage per JLL and product. Report conflicts and gaps.
- [H4 · #62](https://github.com/VANvonZHANG/jll-conda-mapping/issues/62) Check exact file ownership, library interfaces and dependencies for common candidates.
- [H5 · #63](https://github.com/VANvonZHANG/jll-conda-mapping/issues/63) Compare native and candidate libraries in isolated Julia workloads.

The [campaign and coverage report](docs/campaign.md) replay the pilot and all three priority pages. The [static comparison](docs/qualification.md) checks H3 candidates against pinned evidence. The [Julia trial](docs/trial.md) recorded a passing round trip and malformed frame rejection for both libraries in one pinned `libzstd` pair. The project lock requests a different JLL release. Runtime trials require an explicit opt-in. A successful trial still requires a separate approval for reuse within its tested scope.
