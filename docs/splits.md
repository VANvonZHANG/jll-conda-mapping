# Check product coverage across packages

Use the generator's `ProductIndex` to check one set of builds from a solved environment. Supply the SHA-256 digests of the archives in that environment. Each build needs a file inventory in the [input format](../sample/inputs.json).

Run this example from the repository root with the Pixi Python environment. It checks the two HarfBuzz packages from the sample.

```python
import json
from pathlib import Path

from mapping.generate import ProductIndex

sample = json.loads(Path("sample/inputs.json").read_text())
index = ProductIndex(sample["builds"])
jll = next(j for j in sample["jlls"] if j["name"] == "HarfBuzz_jll")
selected = [
    row["build"]["sha256"] for row in sample["builds"]
    if row["build"]["name"] in {"harfbuzz", "libharfbuzz"}
]
result = index.coverage(jll, selected)
for match in result["matches"]:
    print(match["path"], index.builds[match["owner"]]["build"]["name"])
```

All three lines identify `libharfbuzz`. Each match records the digest of the path owner. Its `chain` lists every path and owner through the final file, including any link targets.

To inspect alternatives, call `index.compare(jll)`. It checks each build independently and returns the [candidate record](../schema/candidates-v1.json). A library package and a command package can each have partial coverage even if their selected pair covers every product.

## Interpret the result

- `complete` means every declared product has a file match in the selected builds.
- `partial` and `none` list missing products. Broken links, cycles, paths outside the prefix, and commands without execute permission cannot supply a product.
- `unknown` includes a reason when requirements are unresolved.

Unknown digests, multiple builds of the same package, and overlapping file ownership raise `ValueError`. Choose one build per package and supply inventories with distinct paths. The checker never enumerates combinations, solves dependencies, verifies interfaces, or grants reuse approval.
