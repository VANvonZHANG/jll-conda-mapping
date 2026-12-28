# Roadmap

[简体中文](ROADMAP.zh-CN.md) · [Overview](README.md)

Phases A through E are on the default branch. The [project checks](docs/projects.md) preserve the original locks for five projects. Approvals and runtime checks remain open. Phase F separates discovery from archive checks.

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
