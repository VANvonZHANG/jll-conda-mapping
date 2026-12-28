"""Build the static v1 views from pinned, offline inputs."""

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from .generate import ProductIndex
from .julia import PLATFORM
from .query import references
from .rules import apply_rules, load_rules

ROOT = Path("mappings/v1")
GENERATOR = "0.3.0"


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def current_row(uuid, entry, result, compare):
    row = {"uuid": uuid, "name": entry["name"]}
    if "version" not in entry:
        return {**row, "state": "pending", "reason": entry["reason"]}
    row.update(version=entry["version"], source_tree=entry["source_tree"])
    if result is None:
        return {**row, "state": "unscanned", "reason": "Outside the selected scan"}
    if "reason" in result:
        return {**row, "state": "pending", "reason": result["reason"]}
    jll = result["jll"]
    if not row.items() <= jll.items():
        raise ValueError(f"Scan identity differs from General for {uuid}")
    if "unresolved" not in jll:
        state = "applicable"
    elif jll["unresolved"] == "No artifact for the target platform":
        state = "inapplicable"
    else:
        state = "pending"
    return {**row, "state": state, "record": compare(jll)}


def relations(general, snapshot, sample, compare):
    if general["general_commit"] != snapshot["general_commit"]:
        raise ValueError("Mixed General revisions")
    packages = general["packages"]
    if snapshot["scans"].keys() - packages.keys():
        raise ValueError("Unregistered scan")
    rows = {uuid: current_row(uuid, entry, snapshot["scans"].get(uuid), compare)
            for uuid, entry in packages.items()}
    for pin in sample["jlls"]:
        if pin["uuid"] not in rows:
            continue
        entry = packages[pin["uuid"]]
        if entry.get("pinned_trees", {}).get(pin["version"]) != pin["source_tree"]:
            continue
        row = rows[pin["uuid"]]
        if pin["name"] != row["name"]:
            raise ValueError("Historical pin has a different registered name")
        if pin["version"] == row.get("version"):
            if pin["source_tree"] != row["source_tree"]:
                raise ValueError("Historical pin has a different source tree")
            continue
        row.setdefault("history", []).append(compare(pin))
    return rows


def coverage(rows, builds):
    counts = Counter(row["state"] for row in rows.values())
    matches = [row["record"]["providers"] for row in rows.values() if row["state"] == "applicable"]
    candidates = sum(bool(providers) for providers in matches)
    full = sum(any(p["coverage"] == "complete" for p in providers) for providers in matches)
    return {
        "platform": PLATFORM, "registered": len(rows), "applicable": counts["applicable"],
        "inapplicable": counts["inapplicable"], "pending": counts["pending"],
        "unscanned": counts["unscanned"], "candidate": candidates, "complete": full,
        "partial_only": candidates - full, "no_match": counts["applicable"] - candidates,
        "historical_records": sum(len(r.get("history", [])) for r in rows.values()),
        "conda_builds": len(builds),
    }


def views(general, snapshot, sample, channel, *, rules_path="rules/candidates.toml"):
    index = ProductIndex(channel["builds"])
    rules = load_rules(rules_path)

    def compare(jll):
        return apply_rules(index.compare(jll), index, rules)

    rows = relations(general, snapshot, sample, compare)
    aliases = defaultdict(set)
    lookups = {key: defaultdict(set) for key in ("jll", "build", "product")}
    shards = defaultdict(dict)
    for uuid, row in sorted(rows.items()):
        shards[uuid[0]][uuid] = row
        for kind, key in references(row):
            lookups[kind][key].add(uuid)
            if kind == "build":
                aliases[row["name"]].add(index.builds[key]["build"]["name"])
    provenance = {"format": 1, "generator": GENERATOR, "general_commit": general["general_commit"]}
    files = {
        "conda-forge.json": encode({k: sorted(v) for k, v in aliases.items()}),
        "coverage.json": encode({**provenance, **coverage(rows, index.builds)}),
    }
    for prefix, entries in shards.items():
        files[f"conda-forge/{prefix}.json"] = encode({**provenance, "entries": entries})
    catalog = {
        **provenance,
        "lookup": {kind: {k: sorted(v) for k, v in table.items()} for kind, table in lookups.items()},
        "sha256": {path: hashlib.sha256(blob).hexdigest() for path, blob in files.items()},
    }
    files["index.json"] = encode(catalog)
    validate(files)
    return files


def validate(files):
    record = json.loads(Path("schema/candidates-v1.json").read_text())
    schema = json.loads(Path("schema/views-v1.json").read_text())
    registry = Registry().with_resource("candidates-v1.json", Resource.from_contents(record))
    kinds = {"index.json": "index", "coverage.json": "coverage", "conda-forge.json": "names"}
    for path, blob in files.items():
        kind = kinds.get(path, "shard")
        contract = {"$defs": schema["$defs"], "$ref": f"#/$defs/{kind}"}
        Draft202012Validator(contract, registry=registry).validate(json.loads(blob))


def render():
    inputs = ["data/general.json", "data/scans.json", "sample/inputs.json", "data/channel.json"]
    return views(*(json.loads(Path(path).read_text()) for path in inputs))


if __name__ == "__main__":
    for filename, data in render().items():
        path = ROOT / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
