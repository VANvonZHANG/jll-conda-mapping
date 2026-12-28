import hashlib
import io
import json
import tarfile
import zipfile


def read_build(filename, digest, fetch):
    name, version, build = filename.rsplit("-", 2)
    index = json.loads(fetch(f"https://api.anaconda.org/release/conda-forge/{name}/{version}"))
    relative = f"linux-64/{filename}.conda"
    entries = [d for d in index["distributions"] if d["basename"] == relative]
    if len(entries) != 1 or entries[0]["sha256"] != digest or "main" not in entries[0]["labels"]:
        raise ValueError(f"Unrecognized channel build: {filename}")
    attrs = entries[0]["attrs"]
    if attrs["subdir"] != "linux-64" or attrs["build"] != build:
        raise ValueError(f"Unexpected build identity: {filename}")
    url = f"https://conda.anaconda.org/conda-forge/{relative}"
    archive = fetch(url)
    if hashlib.sha256(archive).hexdigest() != digest:
        raise ValueError(f"Archive digest mismatch: {filename}")
    identity = {
        "name": name, "version": version, "build": build, "subdir": attrs["subdir"],
        "channel": "conda-forge", "sha256": digest, "depends": sorted(attrs["depends"]),
        "url": url,
    }
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        paths = read_paths(package, filename)
        files = read_files(package, filename, paths)
    return {"build": identity, "files": files}


def read_paths(package, filename):
    with package.open(f"info-{filename}.tar.zst") as stream:
        with tarfile.open(fileobj=stream, mode="r|zst") as info:
            for member in info:
                if member.name == "info/paths.json" and member.isfile():
                    return json.load(info.extractfile(member))["paths"]
    raise ValueError(f"Missing file manifest: {filename}")


def read_files(package, filename, paths):
    owned = {p["_path"]: p["path_type"] for p in paths}
    files = {}
    with package.open(f"pkg-{filename}.tar.zst") as stream:
        with tarfile.open(fileobj=stream, mode="r|zst") as payload:
            for member in payload:
                if member.name not in owned or member.isdir():
                    continue
                if member.issym() and owned[member.name] == "softlink":
                    files[member.name] = {"link_target": member.linkname}
                elif member.isfile() and owned[member.name] == "hardlink":
                    files[member.name] = {"executable": bool(member.mode & 0o111)}
    if files.keys() != owned.keys() or len(paths) != len(owned):
        raise ValueError(f"File inventory mismatch: {filename}")
    return files
