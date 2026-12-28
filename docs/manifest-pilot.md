# How much does a metadata read cost?

Run `pixi run --locked manifest-pilot` for offline validation. To make a new observation, use `--collect ../new-pilot` with a fresh destination. This performs two passes over the [same 32 pins](../pilot/report.json) with an initially empty private cache. The cache is discarded afterwards. Only measured counters and their [inputs](../pilot/inputs.json) enter Git.

## Sampling and limits

Of 108,867 [selected](conda-census.md#select-builds) archives, four lack usable transport identities. Partition the remaining 108,863 by format, age (before the upper median timestamp, at or after it, or unknown), size (below 1 MiB or at least that large) and number of selected variants in a release (one or multiple). Cycle through sorted strata, taking the next smallest digest each time. This deliberately gives small groups representation.

Each serial pass allows 180 requests, 16 MiB of response bodies, 180 seconds and 32 MiB of cache writes. Reserve the range plus one overrun byte before a request. Check time between reads and before writes, cap the network timeout by the time left, and stop with unfinished work queued. An OS call already blocking can outlast the deadline. Limits apply per pass. Never retry a rejected range as a full download.

## Observations on Linux

| Pass | Listings | Failed | Unsupported | Queued | Hits | Requests | Response bytes | Cache bytes written | Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cold | 16 | 0 | 16 | 0 | 0 | 52 | 410,429 | 131,542 | 18.324 s |
| Warm | 16 | 0 | 16 | 0 | 16 | 0 | 0 | 0 | 0.361 s |

Time includes sample selection. Process peak RSS through each pass was 323,720 KiB, including the earlier offline replay. The two pilot files add 22,238 bytes or an estimated 4,491 bytes as loose Git blobs (header included, zlib level 1). The selection files separately add 14,486,375 bytes or about 6,700,384 compressed. These estimates exclude Git packing, code and docs.

## What remains uncertain

The 30,944 legacy pins have no supported range reader. For the 77,919 modern pins, multiply each measured stratum mean by its population and sum. For a low and high scenario keep observed costs and assign the remaining pins each stratum's minimum or maximum. Unsampled strata stay outside the projection. With only two observations per modern stratum, the cold estimate of 246,326 requests and 2,131,404,080 response bytes (scenario range 1,171,510,965 to 3,091,297,195) can miss rare failures and large records. These scenarios are neither statistical confidence limits nor an approved budget. The warm result assumes prior successful cache entries. No channel-wide operation is scheduled.
