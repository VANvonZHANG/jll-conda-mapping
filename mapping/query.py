"""Read a commit-pinned static mapping from a local export or HTTP mirror."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from urllib.request import urlopen

from .generate import product_paths


def references(row):
    yield "jll", row["name"]
    records = ([row["record"]] if "record" in row else []) + row.get("history", [])
    for record in records:
        for product in record["jll"]["products"]:
            for _, path in product_paths(product):
                yield "product", path
        for provider in record["providers"]:
            yield "build", provider["build"]["sha256"]
            for match in provider["matches"]:
                if match["via"] == "rule":
                    yield "product", match["path"]


def lookup(root, revision, kind, key):
    if not re.fullmatch("[a-f0-9]{40}", revision):
        raise ValueError("Supply a full mapping commit")
    base = f"{revision}/mappings/v1"

    def read(path):
        if str(root).startswith(("https://", "http://")):
            with urlopen(f"{root.rstrip('/')}/{base}/{path}", timeout=30) as response:
                return response.read()
        return (Path(root) / base / path).read_bytes()

    catalog = json.loads(read("index.json"))
    if catalog["format"] != 1:
        raise ValueError("Unsupported format")
    shards = {}
    for uuid in catalog["lookup"][kind].get(key, []):
        if not re.fullmatch("[a-f0-9-]{36}", uuid):
            raise ValueError("Invalid UUID reference")
        prefix = uuid[0]
        if prefix not in shards:
            path = f"conda-forge/{prefix}.json"
            data = read(path)
            if hashlib.sha256(data).hexdigest() != catalog["sha256"][path]:
                raise ValueError(f"Digest mismatch for {path}")
            shard = json.loads(data)
            if any(shard[k] != catalog[k] for k in ("format", "general_commit", "generator")):
                raise ValueError(f"Inconsistent metadata in {path}")
            shards[prefix] = shard["entries"]
        row = shards[prefix].get(uuid)
        if not row or row["uuid"] != uuid:
            raise ValueError(f"Dangling reference to {uuid}")
        if (kind, key) not in references(row):
            raise ValueError(f"Incorrect {kind} reference to {uuid}")
        yield row


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("revision")
    parser.add_argument("kind", choices=["jll", "build", "product"])
    parser.add_argument("key")
    args = parser.parse_args()
    print(json.dumps(list(lookup(args.root, args.revision, args.kind, args.key)), indent=2))
