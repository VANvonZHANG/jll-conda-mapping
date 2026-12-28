# Roadmap

[简体中文](ROADMAP.zh-CN.md) · [Overview](README.md)

These are planned units. Each has one issue and one pull request with tests. Check the default branch for delivered work.

## A. First replay

Reproduce the same JSON for fixed inputs. Distinguish matches, misses, and unknown variants.

- A1+A2 Define the candidate format and run schema tests with Pixi
- A3+A4 Read pinned JLL requirements and conda-forge file ownership
- A5+A6 Generate and replay the first product matches

## B. Coverage

Report registered and applicable JLLs, candidates, full file coverage, and pending work. Disclose unscanned versions and measure the cost of a full scan.

- B1+B2 Enumerate registered JLLs and parse declaration variants
- B3+B4 Index product owners and represent split providers
- B5+B6 Publish both JSON views and report coverage

## C. Maintenance

Discover new builds daily. Retry interrupted runs without duplicates. Keep the last complete result on failure and skip unchanged commits.

- C1+C6 Recompute changes and recover interrupted updates
- C3 Apply scoped TOML corrections with provenance
- C2+C4+C5 Check daily and commit consistent changes only

## D. Compatibility evidence

Trace each approval to scoped evidence. Preserve failures and apply known revocations even when reading older data.

- D1+D4 Record scoped evidence and counterexamples
- D2+D3 Check interfaces and dependencies against prior evidence
- D5+D6 Review approvals, verify sources and enforce revocations

## E. Project checks

Keep original locks. Separate candidates, file coverage, approvals, actual usability, and unchecked cases. Report potential archive sizes separately from measured savings.

- E Replay public lockfiles and report actual coverage
