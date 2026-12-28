# Check a specific claim

Choose a release and select an archive for each product you intend to check.
Use the [pinned views](queries.md) to find the UUID, full version, product names
and archive digests. For example, to ask about one library in the historical
Zstd release, run this from the repository root.

```sh
pixi run --locked assess 3161d3a3-bdf6-5164-811a-617609db77b4 1.5.7+2 \
  --provider libzstd=47d682b9f6d6ec9eb1a6e6c3e75ea6273e899e78fb7fc59f81d39745009fbc60 \
  --check interface
```

This reads the current checkout without network access. To read another export,
pass `--views` with the directory containing its v1 index. With no observations,
a matching provider returns `Candidate` with `interface` missing. A missing release
returns `Unknown`. A provider that does not match the requested product is an
input error. A detail shard must match the index digest.

## Supply evidence

Repeat `--provider` for a combination and `--check` for each required check.
Pass one or more `--evidence FILE` arguments. Each file follows the
[evidence schema](../schema/evidence-v1.json). A finding records the exact scope,
method, UTC observation time, source links, reason and a pass or failure.
An optional report digest points to supporting metadata. Each finding ID is
the SHA-256 of the sorted, two-space, ASCII-escaped JSON with one final newline.

| Check | What the finding covers |
| --- | --- |
| `product` | Declared products, matched paths and exact owning builds |
| `interface` | The recorded interface comparison against the specified native artifact |
| `dependencies` | The stated dependency comparison for the specified builds |
| `runtime` | A joint workload in one specified Julia environment |

For a runtime check, supply `--runtime FILE` with the Julia distribution and build,
the SHA-256 of the environment description, the caller and the workload.
The runtime fields must match the finding. The check remains missing without a matching run.

## Interpret the answer

The result lists the requested scope, matching finding IDs, their contents and any
missing checks. A matching failure gives `Incompatible` for that comparison, even
if another observation passed. A failed static requirement also blocks a larger
selection that includes it. A positive result requires the exact set of products.
Checking two libraries separately leaves their joint behavior unknown.

`Verified` means the supplied observations covered the requested checks.
For example, checking libzstd leaves both zstd and zstdmt untested.
The command does not establish trust in a contributor, approve reuse, install
a package or execute an upstream library. The daily candidate refresh has no
write path to evidence or reviewer decisions.
