# Resume a manifest campaign

Run `pixi run --locked campaign` offline to replay the pilot and the three priority pages. The queue covers recent builds and exact project locks in the [selection](conda-census.md). A digest can count in both pending groups. Legacy archives, excluded locks, skipped inputs and failed reads have separate counts. Only a finished page removes its pins from the queue.

## Collect one page

Choose a private work directory and a separate output directory outside the checkout. Keep both between runs. These commands make live range requests. The first stops with an error after at most two requests. Repeat it to check the limit. The second resumes under the same grant.

```sh
pixi run --locked campaign --work ../work --collect ../pages --page 0 --grant 1 --requests 2
pixi run --locked campaign --work ../work --collect ../pages --page 0 --grant 1
pixi run --locked manifest-batch --replay ../pages/page-0
```

Use the reported `next_page` to choose a later digest page. To use another baseline, repeat `--batch DIR` for **all** seed batches on every call. To reproduce the priority campaign, use `--batch manifests --batch priority` with `--priority 1`, then `--priority 2`. Never import the filtered project comparison as a complete batch.

## Stop and recover

One grant covers 180 requests, 16 MiB of response bodies, 180 seconds of batch reading and 32 MiB of private listings and checkpoints. This excludes headers, index and seed replay, the ledger itself and published JSON. Each command runs one page. Retrying the same grant number keeps the cumulative ceilings. The optional request ceiling applies to that invocation's cumulative total. Increase the grant number by one only after a separate allowance decision. No scheduled job does this.

The campaign locks its work directory. It checks the grant size, selection, reader, seed rows and completed pages before each read. A crash can consume the remaining time and the last reserved bytes. A restart may repeat an unfinished pin. After repeated HTTP 429 responses, stop until the service permits another attempt. Resume the active page with the same inputs. Other terminal failures remain visible. A completed failure requires a separately budgeted new campaign without the failed seed to retry.

If replay detects damage, restore the affected files from a trusted copy of the same revision. Preserve the latest ledger. Never roll it back or reset a missing balance. If you cannot recover it, count the old grant as spent. Start a separate campaign only with a new allowance and validated seeds.

## Check the two new pages

A single run on the frozen selection stopped after two requests and 248 body bytes. Repeating the cap issued no requests. With the same grant, [page one](../campaign/priority-1/report.json) finished after 97 more requests and [page two](../campaign/priority-2/report.json) took three. The run used 102 requests, 503,018 body bytes, 36.17 seconds of batch time and 273,624 bytes of private listings and checkpoints. All 33 reads succeeded without retries. Repeating the completed page left all counters unchanged.

The four new JSON blobs total 247,339 bytes. They occupied 29,253 bytes as local loose Git objects before packing. To measure your checkout, sum the first column for content size and the second for local object size. Packing and compression can change the second figure.

```sh
git ls-files -s campaign | awk '{print $2}' | git cat-file --batch-check='%(objectsize) %(objectsize:disk)'
```

Page one adds libXext and libXfixes to the pilot and page zero. Page two adds no distinct product. This completes the priority list. The remaining 77,838 modern archives include 358 exact locks. Stop here until another scope and budget are approved.

## Measure coverage offline

Run `pixi run --locked coverage` for the pilot and all three priority pages. To compare the earlier result, run `pixi run --locked coverage --batch manifests --batch priority`. The report checks a fresh rebuild against an incremental update of the pilot shards. It pins the General revision, product queries, selection and resulting shards. Historical batches have a [separate replay](historical-batches.md).

The four batches contain 81 modern listings and 16 unsupported archives. Of 4,947 distinct products in the frozen scan, 94 have a path or SONAME alternative. Of 1,959 JLLs, 25 have declarations for every requested product, seven have partial matches, 940 have no matches and 987 have no product queries. All 25 also have a single build that declares every product. The report counts a union across builds separately because variants can conflict.

Read each UUID's `owners` by product. Alternative paths in the same archive count once. For 60 products across 19 JLLs, more than one archive declares a match. This includes alternative builds of one package. No declaration proves compatibility, resolves a link or selects a working environment.

The report replays five project locks in six environments. The verified inventory still has 47 complete and 18 partial rows among 482 external JLL rows. Its 118 unchecked rows and zero confirmed approvals remain separate from the declaration counts. The priority sample targets known gaps. It cannot estimate a channel-wide hit rate.
