"""Inspect exact Conda archives without installing them."""

import hashlib
import io
import json
import posixpath
import tarfile
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from .conda import read_paths


def _files(payload, paths=None):
    files = {}
    for member in payload:
        path = member.name
        if member.isdir():
            continue
        if path == "info/paths.json" and member.isfile():
            if paths is not None:
                raise ValueError("Duplicate file manifest")
            paths = json.load(payload.extractfile(member))["paths"]
        if path.startswith("info/"):
            continue
        if path in files:
            raise ValueError(f"Duplicate payload entry: {path}")
        if member.issym():
            files[path] = {"link_target": member.linkname}
        elif member.islnk():
            if member.linkname not in files or "link_target" in files[member.linkname]:
                raise ValueError(f"Unresolved archive hardlink: {path}")
            files[path] = files[member.linkname]
        elif member.isfile():
            files[path] = {"executable": bool(member.mode & 0o111)}
        else:
            raise ValueError(f"Unsupported payload entry: {path}")

    if paths is None:
        raise ValueError("Missing file manifest")
    owned = {p["_path"]: p["path_type"] for p in paths if p["path_type"] != "directory"}
    actual = {path: "softlink" if "link_target" in entry else "hardlink"
              for path, entry in files.items()}
    if owned != actual or len({p["_path"] for p in paths}) != len(paths):
        raise ValueError("File inventory mismatch")
    return files


def _inventory(build, fetch):
    url = build["url"]
    data = fetch(url)
    if len(data) != build["size"] or hashlib.sha256(data).hexdigest() != build["sha256"]:
        raise ValueError(f"Locked archive mismatch: {url}")
    archive = io.BytesIO(data)
    if url.endswith(".tar.bz2"):
        with tarfile.open(fileobj=archive, mode="r|bz2") as payload:
            return _files(payload)
    filename = url.rsplit("/", 1)[1].removesuffix(".conda")
    with zipfile.ZipFile(archive) as package:
        paths = read_paths(package, filename)
        with package.open(f"pkg-{filename}.tar.zst") as stream:
            with tarfile.open(fileobj=stream, mode="r|zst") as payload:
                return _files(payload, paths)


def reachable(inventory, roots):
    links = defaultdict(set)
    for files in inventory.values():
        for path, entry in files.items():
            if "link_target" in entry:
                target = posixpath.join(posixpath.dirname(path), entry["link_target"])
                links[path].add(posixpath.normpath(target))
    needed = set(roots)
    pending = list(needed)
    while pending:
        for path in links.get(pending.pop(), ()):
            if path not in needed:
                needed.add(path)
                pending.append(path)
    return {key: {path: files[path] for path in files.keys() & needed}
            for key, files in inventory.items()}


def inventories(builds, roots, fetch):
    if any(key != build["sha256"] for key, build in builds.items()):
        raise ValueError("Inconsistent locked archive identity")
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = pool.map(lambda build: _inventory(build, fetch), builds.values())
        return reachable(dict(zip(builds, results)), roots)
