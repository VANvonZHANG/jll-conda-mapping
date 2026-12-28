# Reproduce the library comparisons

Run `pixi run --locked qualify` offline to recompute the
[findings](../qualification/evidence.json) from the [recorded dynamic symbol tables](../qualification/reports.json).
Each comparison is keyed by its scope digest. Each finding points back to the
report digest, the two original archives and a prior study.

For a new measurement on Linux, install GNU readelf and use a host with
`/proc/self/fd`. Tests also need a C compiler to build a small synthetic library.
Run the following command with an unused destination.

```sh
pixi run --locked qualify --verify-archives --collect ../comparison
```

This is an explicit network operation, separate from scheduled collection.
The [plan](../qualification/plan.json) selects releases in the [frozen sample](../sample/inputs.json).
Each library pin is the digest of its complete native report, including the
resolved path, file digest and symbol lists. A changed native baseline requires
separate review. An empty callable baseline cannot pass.
The reader checks the pinned wrapper's artifact tree, both archive digests,
the provider link chain and file identities. It opens a temporary library file
for readelf and never loads it. Only JSON metadata remains. Review the new
reports and findings together. A new observation time changes the report ID.

## What the four comparisons show

| Native baseline and library | conda-forge build | Result against that baseline |
| --- | --- | --- |
| Zstd_jll 1.5.7+2 libzstd | zstd 1.5.7 hb78ec9c_7 | All 189 native exports present |
| Zstd_jll 1.5.7+2 libzstd | zstd 1.6.0 h5c3369b_0 | Missing ZSTD_copyCCtx and ZSTD_copyDCtx |
| Libiconv_jll 1.18.0+0 libcharset | libiconv 1.18 h0cb94f2_3 | All four native function names present |
| Libiconv_jll 1.18.0+0 libiconv | libiconv 1.18 h0cb94f2_3 | All eleven native function names present |

The interface check requires the same ELF class, architecture, byte order
and SONAME and all defined native dynamic function names, including versions.
The report also lists all export differences. Both Libiconv libraries lack
three non-function symbols, `__bss_start`, `_edata` and `_end`. The callable-name
check makes no claim about data symbols, signatures or behavior.
The dependency check compares direct DT_NEEDED names. It does not resolve a
runtime dependency graph, search paths or version requirements.

The [Zstd study](https://github.com/VANvonZHANG/rgv/blob/e781f74cbc684b8e618d8e752bc23d09c9191798/docs/reuse-records.md)
and [Libiconv study](https://github.com/VANvonZHANG/rgv/blob/e781f74cbc684b8e618d8e752bc23d09c9191798/docs/reuse-libiconv.md)
motivated these comparisons. Their runtime results and approvals do not transfer.
The two missing functions concern this precise native baseline. Neither the
command-line tools nor the libraries in combination were tested here.

## Inspect a counterexample

```sh
pixi run --locked assess 3161d3a3-bdf6-5164-811a-617609db77b4 1.5.7+2 \
  --provider libzstd=9be09472e95d66a2785b4cea74e7705b3da1e31202d5fcf6127aaa4d8557eb61 \
  --check interface --evidence qualification/evidence.json
```

The result is `Incompatible` for this interface comparison. See the
[assessment guide](evidence.md) for the exact scope and missing evidence rules.
