"""Inspect two pinned Linux libraries without loading either one."""

import hashlib
import io
import re
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile

from .generate import match_product, resolve
from .julia import PLATFORM, TARGET, select_artifact
from .registry import download


def tool_version():
    return subprocess.check_output(["readelf", "--version"], text=True, env={"LC_ALL": "C"}).splitlines()[0]


def inspect_elf(data):
    if not data.startswith(b"\x7fELF"):
        raise ValueError("Expected an ELF library")
    with tempfile.TemporaryFile() as file:
        file.write(data)
        file.flush()
        fd = file.fileno()
        result = subprocess.run(
            ["readelf", "--wide", "--file-header", "--dynamic", "--dyn-syms", f"/proc/self/fd/{fd}"],
            env={"LC_ALL": "C"}, pass_fds=(fd,), capture_output=True, text=True, timeout=30,
        )
    if result.returncode or result.stderr:
        raise ValueError(f"readelf failed: {result.stderr.strip()}")
    header = dict(re.findall(r"^\s*(Class|Machine|Data|Type):\s+(.+)$", result.stdout, re.M))
    sonames = re.findall(r"\(SONAME\).*?\[(.+?)\]", result.stdout)
    if not header.get("Type", "").startswith("DYN ") or len(sonames) != 1:
        raise ValueError("Expected a shared library with one SONAME")
    exports, functions = set(), set()
    for line in result.stdout.splitlines():
        fields = line.split()
        if (len(fields) >= 8 and fields[0].endswith(":") and fields[4] in {"GLOBAL", "WEAK", "UNIQUE"}
                and fields[5] in {"DEFAULT", "PROTECTED"} and fields[6] != "UND"):
            exports.add(fields[7])
            if fields[3] in {"FUNC", "IFUNC"}:
                functions.add(fields[7])
    if not exports:
        raise ValueError("No defined dynamic exports")
    return {
        "file_sha256": hashlib.sha256(data).hexdigest(),
        "machine": " / ".join(header[key] for key in ("Class", "Machine", "Data")),
        "soname": sonames[0],
        "needed": sorted(re.findall(r"\(NEEDED\).*?\[(.+?)\]", result.stdout)),
        "exports": sorted(exports),
        "functions": sorted(functions),
    }


def inspect_member(archive, path, inventory=None):
    members = {}
    files = {}
    for entry in archive:
        name = entry.name.removeprefix("./")
        if entry.isdir():
            continue
        if name in members or any(part in ("", ".", "..") for part in name.split("/")):
            raise ValueError(f"Duplicate or unsafe library archive path: {name}")
        members[name] = entry
        if entry.issym():
            files[name] = {"link_target": entry.linkname}
        elif entry.isfile():
            files[name] = {"executable": bool(entry.mode & 0o111)}
    chain = resolve(path, files)
    if not chain:
        raise ValueError(f"Missing or unsafe library: {path}")
    if inventory is not None and any(files[key] != inventory.get(key) for key in chain):
        raise ValueError(f"Link chain differs from pinned inventory: {path}")
    target = members[chain[-1]]
    if target.size > 256 * 1024 * 1024:
        raise ValueError("Library exceeds the inspection size limit")
    return {"path": chain[-1], **inspect_elf(archive.extractfile(target).read())}


def verified(source, fetch):
    data = fetch(source["url"])
    if hashlib.sha256(data).hexdigest() != source["sha256"]:
        raise ValueError("Archive digest mismatch")
    return io.BytesIO(data)


def inspect_pair(jll, item, product, fetch=download):
    if jll["platform"] != PLATFORM or product not in jll["products"] or product["kind"] != "library":
        raise ValueError("Expected a declared library for the target platform")
    if (not re.fullmatch(r"[a-f0-9]{40}", jll["commit"])
            or not re.fullmatch(r"[a-f0-9]{40}", jll["artifact_tree"])
            or not re.fullmatch(r"[A-Za-z0-9_]+_jll", jll["name"])):
        raise ValueError("Expected a pinned Julia wrapper")
    match = match_product(product, item["files"])
    if not match:
        raise ValueError("No matching library in the selected inventory")
    repo = f"JuliaBinaryWrappers/{jll['name']}.jl"
    url = f"https://raw.githubusercontent.com/{repo}/{jll['commit']}/Artifacts.toml"
    variants = tomllib.loads(fetch(url).decode())[jll["artifact"]]
    if (not isinstance(variants, list)
            or select_artifact(variants).get("artifact_tree") != jll["artifact_tree"]):
        raise ValueError("Unresolved or inconsistent native artifact")
    variant, = [row for row in variants if TARGET.items() <= row.items()]
    source = variant["download"][0]
    if not source["url"].startswith(f"https://github.com/{repo}/releases/download/"):
        raise ValueError("Unexpected native artifact source")
    with tarfile.open(fileobj=verified(source, fetch), mode="r:gz") as archive:
        native = inspect_member(archive, product["path"])
    build = item["build"]
    filename = f"{build['name']}-{build['version']}-{build['build']}"
    if (build["subdir"] != "linux-64" or build["channel"] != "conda-forge"
            or not re.fullmatch(r"[a-z0-9_.-]+-[A-Za-z0-9_.+]+-[A-Za-z0-9_.+]+", filename)
            or build["url"] != f"https://conda.anaconda.org/conda-forge/linux-64/{filename}.conda"):
        raise ValueError("Unexpected provider source")
    with zipfile.ZipFile(verified(build, fetch)) as package:
        with package.open(f"pkg-{filename}.tar.zst") as stream:
            with tarfile.open(fileobj=stream, mode="r:zst") as archive:
                provider = inspect_member(archive, match["path"], item["files"])
    return {
        "native": {"url": source["url"], "sha256": source["sha256"], **native},
        "provider": {"url": build["url"], "sha256": build["sha256"], **provider},
    }
