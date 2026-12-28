# Review a complete product selection

A signed decision answers one question. Did a reviewer authorized by the
consumer approve this exact JLL release, product set, provider selection and
runtime workload? A consumer must still check its actual files and environment.
There are [no official approvals](../reviews/README.md) in this revision.

## Authority and evidence

Choose an origin and obtain its public keys independently of the mapping and
review files. Provide that policy as a local JSON file. An empty key set denies
every signature. The verifier never imports a key from a review bundle.

```json
{
  "origin": "https://github.com/VANvonZHANG/jll-conda-mapping",
  "keys": {}
}
```

Each key entry maps a reviewer ID to a lowercase hex encoding of a raw 32-byte
Ed25519 public key. One listed reviewer can sign the full inventory for that
origin. Choosing that signer delegates both approval and revocation authority.
Keep private policies and their data separate. A private origin gets its own
cache and remains visible in the result. The signer attests to the review URL
and observations. The offline reader does not contact GitHub to check PR votes
or fetch sources.

Every approval cites a PR at the origin, a reason, a scope, runtime conditions
and finding IDs. The minimum is one successful finding for **each** of product,
interface, dependencies and runtime. Each must cover the exact combination of
all declared products and the selected builds. Runtime evidence must match the
Julia distribution, Julia build, environment digest, caller and workload.
A failed applicable check vetoes an active approval even when omitted from
its citation list. Individual library checks cannot certify a pair or a command.
See the [finding format](evidence.md) and [review schema](../schema/review-v1.json).

## Prepare and review

1. Open a review PR and record its URL. Examine the pinned inputs, original
   source links, reports and workload results. Select a full Git commit already
   present in the local repository. Keep the review PR separate from this commit.
2. Write the schema's `payload` as `request.json`, omitting the two computed
   digest fields. Include the origin, reviewer, positive sequence, UTC issue
   and expiry times, mapping commit, approvals and revocations. Use a higher
   sequence for changes. Keep previous approvals, revocations and counterexamples.
3. To revoke an approval, append a revocation with its target approval digest,
   review PR URL and reason. Preserve the original evidence. Revocation remains
   possible after a provider leaves the current mapping. A revoked selection
   cannot be reissued for the same scope and runtime.
4. Prepare an unsigned proposal from local Git objects. The command reads the
   committed index and the shards for active approvals, ignoring working-tree edits.

```sh
pixi run --locked review prepare request.json evidence.json > proposal.json
```

Have the authorized reviewer check the proposal and sign
`mapping.review.signing_bytes(proposal["payload"])` outside automation.
The message is the ASCII prefix `jll-conda-mapping/review/v1`, one zero byte
and the [canonical JSON encoding](../mapping/publish.py) of the payload.
Add the lowercase hex signature as the top-level `signature` field.
The verifier uses [Ed25519 verification](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ed25519/).
The signature covers the index and evidence digests. The index binds each detail
shard. Approval, finding and snapshot IDs hash the canonical approval, finding
and payload objects respectively.

```sh
pixi run --locked review --policy policy.json verify --check-git reviews/current.json
```

Submit the verified inventory for review. CI checks a present inventory against
the pinned Git objects and the repository's independently configured
`REVIEW_POLICY` variable. Until maintainers configure that public policy,
an inventory cannot pass this check. Consumers choose their own trusted policy.
A successful standalone verification does not establish the latest known state.

## Sync explicitly and inspect offline

Use a trusted local cache directory on Linux. Obtain the complete inventory
from a pinned revision of the chosen origin. Check its source before first use.
The commands below never download data. The sync command prints snapshot and
approval IDs. Use those values for the historical lookup.

```sh
pixi run --locked review --policy policy.json sync reviews/current.json ../review-cache
pixi run --locked review --policy policy.json inspect ../review-cache "$snapshot" "$approval"
```

The reader verifies both the historical and latest signed bundles. It reports the
origin, last sync, freshness and the applicable decision. Only `Approved` returns
a successful inspection exit code. A newer revocation overrides an older approval
even after expiry. A missing bundle returns `OfflineMiss`, damaged or untrusted
data returns `Corrupt`, and a missing decision returns `Unknown`.

V1 limits each signed lifetime to seven days. This bounds offline use of an old
review while allowing several days without connectivity. The earlier expiry of
the historical and current inventories applies. A clock behind the last sync
or an expired approval returns `Stale`. Downloading the same inventory again
cannot extend its lifetime. Offline clients cannot see a revocation they have
never received.

Sync checks the sequence and retained history under an exclusive per-origin
lock. It writes the checkpoint first. An interruption can leave a missing bundle
but cannot expose an older approval as current. Sync the same valid inventory
again to repair the latest damaged bundle. Protect the checkpoint and local
clock. If the checkpoint is lost or damaged, recover it from trusted storage.
Do not reset it to bypass a rejection. A local attacker who can roll back the
entire cache and trusted clock is outside this model. The sequence and expiry
checks draw on the [TUF rollback and freshness model](https://theupdateframework.github.io/specification/latest/).
This project implements its own smaller review format.
