# Compare metadata with verified project inventories

Run `pixi run --locked compare-projects` offline. It checks the [phase E baseline](projects.md), regenerates the [comparison](../projects/comparison/report.json) from [recorded observations](../projects/comparison/inputs.json) and checks both files byte for byte. CI runs this replay. To take a new measurement, use `pixi run --locked compare-projects --collect ../measurement` with an unused destination. Network results can change.

## Conda traffic

Both passes used the same 538 unique archive digests across five projects and six environments. The first started with an empty private cache. The second reused it immediately. The online command discards its temporary cache after the second pass. The snapshot keeps counters and declared paths relevant to the selected products.

| Format and pass | Builds | Listings | Unchecked | Cache hits | Requests | Body bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| .conda, first | 487 | 483 | 4 | 0 | 1,578 | 16,617,568 |
| .conda, repeat | 487 | 483 | 4 | 483 | 6 | 9,927 |
| .tar.bz2, each pass | 51 | 0 | 51 | 0 | 0 | 0 |

The four failed reads were three HTTP 303 redirects and one Zstandard window above the decoder limit. The reader retried them because failures never enter the cache. Legacy archives have no separately addressable metadata member. The reader skipped them without a request. Any of these 55 builds could own additional paths.

The locked archives total 2,111,817,059 bytes. That figure sums lockfile sizes once per digest. The comparison reuses the earlier verified inventories without downloading those archives again. Body bytes count only bytes the application read for Conda metadata. They exclude HTTP headers, TLS, unread responses, setup, Julia declarations and lockfiles. This single pair of observations measures neither speed nor user savings.

## Which owners were visible

The 343 external JLL entries yield 482 comparisons because one project has two environments. Both passes found declared paths on 65 rows. Another 118 rows had unresolved Julia declarations. The comparison counts a product, search path and owner digest once within each row.

- All 162 first-path ownership records selected by the verified baseline appeared in the declarations.
- The 121 additional hits were SONAME paths. Of these, 108 had the same first owner. The other 13 pointed to builds already present elsewhere in the verified product's link chain. Those build identities alone cannot confirm a particular link target.
- The three Wflow.jl HarfBuzz products still point to `libharfbuzz`. The Libuuid rows retain their Fontconfig callers and the distinct Ribasim coupled build. Both HDF5 versions still require MPI selection.

The [baseline](../projects/report.json) counts 47 complete rows and 29 distinct artifact trees totalling 41,461,942 compressed bytes. Those numbers come from prior file checks and release headers. Metadata alone leaves archive integrity, executable permissions and link targets unchecked. Binary compatibility, runtime behavior, approval and actual savings remain unmeasured.
