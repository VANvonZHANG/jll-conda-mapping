# Measure one historical batch

Run `pixi run --locked history-batch` offline. The [observations](../history/report.json) use the [frozen General queries](discovery-refresh.md). The current index and project approvals stay unchanged. Older declarations are separate evidence. They can reveal search paths but cannot verify file contents, compatibility or usability.

## Choose the next eight

Subtract selected variants, including exact old locks and transport exclusions, from 844,318 census variants. This leaves 735,451 historical variants. Seven have unsupported identities. Of 735,444 eligible variants, we drew eight, leaving 735,443 historical variants including the seven exclusions. Dual encodings occupy a single slot. Prefer the modern encoding even when both exist.

Prioritize requested name and version pairs. Then try providers that declared products in the exact project locks where the initial batch lacks a hit for that JLL and product. This is a sampling hint only. Finally consider other historical releases. Within each tier alternate modern and legacy formats, rotating through releases ranked by the digest of name and version. Choose filenames in ascending order within each release. The [evidence](../history/evidence.json) includes requested withdrawals and an example per withdrawal category when available. Offline replay checks the recorded draw against aggregate counts. Only a matching full index can establish that no earlier filename was omitted.

## Measure and stop

The first batch used no explicit requests for versions. Four modern archives returned listings and four legacy archives were unsupported. The [one grant](../history/grant.json) used 12 range requests, 51,210 response bytes and 12,337 bytes of private metadata storage. The four historical files add 20,743 bytes, about 5,358 bytes with loose Git blob headers and zlib level 1. Against 4,947 General products, the current sample matched two. This batch added eight distinct UUID and product pairs. No result changes attribution in the current sample.

Stop after one batch, on the first exhausted [pilot budget](manifest-pilot.md), or when there is no eligible work. Inspect failures, remaining counts, transfer and marginal matches before granting more work. No automatic continuation. A stopped invocation reports its own costs and stages nothing. Record each grant separately when resuming. The staged grant describes only the completing invocation.

## Recollect or extend

Use a private work directory and a new destination. A local compressed index must match the G2 digest. Omitting `--index` requests that same digest from upstream and stops if the response changed.

```sh
pixi run --locked history-batch --collect ../first --work ../private --index ../repodata.json.zst
pixi run --locked history-batch --prior ../first --collect ../second --work ../private --index ../repodata.json.zst
pixi run --locked history-batch --prior ../first --replay ../second
```

For later draws, pass every completed historical directory in order with repeated `--prior DIR`. Add `--request NAME VERSION` during collection to prioritize a particular release. Only pins from the same source revision qualify. Reuse a work directory to resume an interrupted batch. A new manual invocation grants another budget. Never add the work directory or compressed index to Git.
