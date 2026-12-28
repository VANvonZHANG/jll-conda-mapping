import hashlib
import re
import tomllib
from collections import defaultdict
from pathlib import PurePosixPath
from uuid import UUID

import yaml


def _read(repo, pin, fetch):
    if not re.fullmatch(r"[\w-]+/[\w-][\w.-]*", repo) or not re.fullmatch("[a-f0-9]{40}", pin["commit"]):
        raise ValueError("Expected a repository and a full commit")
    files = pin["files"]
    manifest, = [PurePosixPath(p) for p in files if PurePosixPath(p).name == "Manifest.toml"]
    if not all(re.fullmatch(r"[\w-][\w.-]*", part) for part in manifest.parts) or files.keys() != {
        str(manifest), str(manifest.with_name("Project.toml")), "pixi.lock"
    }:
        raise ValueError("Expected a Julia project and manifest pair and root pixi.lock")
    data = {}
    for path, digest in files.items():
        blob = fetch(f"https://raw.githubusercontent.com/{repo}/{pin['commit']}/{path}")
        if hashlib.sha1(f"blob {len(blob)}\0".encode() + blob).hexdigest() != digest:
            raise ValueError(f"Git blob mismatch for {repo}/{path}")
        data[PurePosixPath(path).name] = blob
    return data


def _identity(name, entry):
    identity = {"name": name, **{k: entry[k] for k in ("uuid", "version") if k in entry}}
    if "git-tree-sha1" in entry:
        identity["source_tree"] = entry["git-tree-sha1"]
    return identity


def _julia(files, packages):
    project = tomllib.loads(files["Project.toml"].decode())
    manifest = tomllib.loads(files["Manifest.toml"].decode())
    callers = defaultdict(list)
    for dep in project.get("deps", {}):
        callers[dep].append(_identity(project.get("name", "Project.toml"), project))
    trees, bundled = {}, []
    for name, rows in sorted(manifest["deps"].items()):
        entry, = rows
        identity = _identity(name, entry)
        for dep in entry.get("deps", []):
            callers[dep].append(identity)
        if not name.endswith("_jll"):
            continue
        if "source_tree" not in identity:
            bundled.append(name)
            continue
        tree = identity["source_tree"]
        if str(UUID(entry["uuid"])) != entry["uuid"] or not entry.get("version"):
            raise ValueError(f"Invalid package identity for {name}")
        if not re.fullmatch("[a-f0-9]{40}", tree) or packages.setdefault(tree, identity) != identity:
            raise ValueError(f"Invalid or conflicting source tree for {name}")
        trees[tree] = name
    jlls = {tree: callers[name] for tree, name in trees.items()}
    return {"jlls": jlls, "bundled": bundled}


def locked_build(url, row):
    match = re.fullmatch(
        r"https://(?:conda\.anaconda\.org/conda-forge|(?:repo\.)?prefix\.dev/julia-forge)/"
        r"(linux-64|noarch)/([a-z0-9_.-]+)-([A-Za-z0-9_.+!]+)-([A-Za-z0-9_.]+)\.(?:conda|tar\.bz2)",
        url,
    )
    digest, size = row["sha256"], row["size"]
    if not match or not re.fullmatch("[a-f0-9]{64}", digest) or type(size) is not int or size <= 0:
        raise ValueError(f"Invalid locked build: {url}")
    subdir, name, version, build = match.groups()
    return {
        "name": name, "version": version, "build": build, "sha256": digest,
        "url": url, "size": size, "channel": url.split("/")[3], "subdir": subdir,
    }


def _environments(blob, builds):
    lock = yaml.load(blob, Loader=yaml.CSafeLoader)
    if lock["version"] not in (4, 7):
        raise ValueError("Unsupported pixi.lock version")
    rows = {}
    for row in lock["packages"]:
        url = row.get("conda") if lock["version"] == 7 else row.get("url")
        if url and rows.setdefault(url, row) != row:
            raise ValueError(f"Conflicting records for {url}")
    environments = {}
    for name, env in lock["environments"].items():
        refs = env["packages"].get("linux-64", [])
        urls = [ref["conda"] for ref in refs if "conda" in ref]
        selected = [locked_build(url, rows[url]) for url in urls]
        packages = {b["name"] for b in selected}
        if "julia" not in packages:
            continue
        if len(packages) != len(selected):
            raise ValueError(f"Repeated locked package in {name}")
        for build in selected:
            if builds.setdefault(build["sha256"], build) != build:
                raise ValueError(f"Conflicting locked build: {build['url']}")
        environments[name] = sorted(b["sha256"] for b in selected)
    if not environments:
        raise ValueError("Missing linux-64 environment with Julia")
    return environments


def locks(pins, fetch):
    projects, packages, builds = {}, {}, {}
    for repo, pin in pins.items():
        files = _read(repo, pin, fetch)
        projects[repo] = {
            **_julia(files, packages),
            "environments": _environments(files["pixi.lock"], builds),
        }
    return {"projects": projects, "packages": packages, "builds": builds}
