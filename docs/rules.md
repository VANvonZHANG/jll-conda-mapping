# Correct a candidate match

Edit [rules/candidates.toml](../rules/candidates.toml) when a specific Conda
build provides a product under another path or an automatic match is wrong.
A rule can change a **candidate**. It cannot approve a build, establish ABI
compatibility, override a failed scan or restore a withdrawn build.

Copy the UUID, full version (including the Julia build suffix), source tree
and declared product name from the JLL record. Copy the archive SHA-256 and
file path from the active conda-forge linux-64 inventory. These fields select
one product in one build for one x86_64-linux-gnu JLL release.

For the first rule, replace `rule = []` with a table like this fictional example.
Append more `[[rule]]` tables for other targets.

```toml
[[rule]]
id = "example-renamed-tool"
action = "alias"
uuid = "01234567-89ab-cdef-0123-456789abcdef"
version = "1.2.3+1"
source_tree = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
sha256 = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
product = "tool"
path = "bin/new"
reason = "The package installs bin/tool as bin/new."
source = "https://example.org/change/1"
```

| Action | Automatic result for this product and build | Effect |
| --- | --- | --- |
| `alias` | No match | Use an alternate filename in the declared directory. |
| `add` | No match | Use an owned path, including one in another directory. |
| `correct` | Match | Replace the match with a different owned path. |
| `exclude` | Match | Remove the match. Omit `path`. |

Use a unique ID and a public HTTPS link to supporting evidence. The generator
records the link without fetching it. Each target accepts just one rule.
The generator rejects unknown fields, duplicate IDs and conflicting targets.
Paths must be relative to the package root. Every link must resolve within
that build and commands must resolve to an executable file. Even a matching
SONAME cannot rescue an invalid path.

## Check the result

Run `pixi run --locked views` and inspect the affected record in
`mappings/v1/conda-forge/`. Its top-level providers and coverage reflect the
edits. The `automatic` field preserves the original record and `rules` lists
applied tables in ID order. New or replacement matches have `via = "rule"`.
Excluding the last match removes that provider. If none remain, the record
becomes `Unknown`.

A different release, tree or archive digest leaves the rule inactive. For
an active target, an undeclared product, invalid file or unexpected automatic
result stops generation. Review the evidence before updating the rule.
Remove a rule and regenerate to restore the automatic result. Restore
`rule = []` when removing the last rule.
