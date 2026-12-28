"""Read the declaration files of a single pinned JLL without fetching an archive."""

import argparse
import hashlib
import json
import os
import re
import tomllib
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

from jsonschema import ValidationError

from .julia import declarations
from .project_julia import checked_declaration
from .registry import jll_validator

API = "https://api.github.com/repos/JuliaBinaryWrappers/"
RAW = "https://raw.githubusercontent.com/JuliaBinaryWrappers/"
MAX_BYTES = 16 * 1024 * 1024


class _Unavailable(ValueError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_source(url):
    request = Request(url, headers={"User-Agent": "jll-conda-mapping/0.2"})
    if url.startswith(API) and "/git/blobs/" in url:
        request.add_header("Accept", "application/vnd.github.raw+json")
    if url.startswith(API) and (token := os.environ.get("GITHUB_TOKEN")):
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with build_opener(_NoRedirect()).open(request, timeout=30) as response:
        if response.status != 200:
            raise _Unavailable("Unexpected declaration response")
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise _Unavailable("Declaration response exceeds size limit")
        return data


def _inspect(entry, fetch, sizes):
    name, version = entry["name"], entry["version"]
    tree, uuid = entry["source_tree"], entry["uuid"]
    if (not re.fullmatch(r"[a-zA-Z0-9_]+_jll", name) or not re.fullmatch(r"[a-f0-9]{40}", tree)
            or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:\+[0-9]+)?", version)
            or str(UUID(uuid)) != uuid):
        raise _Unavailable("Invalid pinned JLL identity")

    tree_url = f"{API}{name}.jl/git/trees/{tree}?recursive=1"
    listing = json.loads(fetch(tree_url))
    if listing["sha"] != tree or listing["truncated"] is not False:
        raise _Unavailable("Incomplete or mismatched Git tree")
    files = {item["path"]: item for item in listing["tree"]}
    if len(files) != len(listing["tree"]):
        raise _Unavailable("Duplicate Git tree path")
    tag = quote(f"{name.removesuffix('_jll')}-v{version}")
    raw_base = f"{RAW}{name}.jl/{tag}/"
    observed, blobs = {}, {}

    def read(path):
        if path not in files:
            if path == "JLL.toml":
                return None
            raise _Unavailable(f"Missing {path}")
        item = files[path]
        if (item["type"] != "blob" or item["mode"] not in ("100644", "100755")
                or type(item["size"]) is not int or not 0 < item["size"] <= MAX_BYTES):
            raise _Unavailable(f"Unsupported Git entry for {path}")
        if not re.fullmatch("[a-f0-9]{40}", item["sha"]):
            raise _Unavailable("Invalid Git blob identifier")
        try:
            data = fetch(raw_base + path)
        except HTTPError as error:
            if error.code != 404:
                raise
            error.close()
            blobs[path] = f"{API}{name}.jl/git/blobs/{item['sha']}"
            data = fetch(blobs[path])
        digest = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        if digest != item["sha"] or len(data) != item["size"]:
            raise _Unavailable(f"Git blob mismatch for {path}")
        observed[path] = digest
        return data

    project = tomllib.loads(read("Project.toml").decode())
    if any(project.get(key) != entry[key] for key in ("name", "version", "uuid")):
        raise _Unavailable("Project identity differs from pinned JLL")
    identity = {
        "name": name, "uuid": uuid, "version": version, "source_tree": tree,
        "source_url": f"https://storage.julialang.net/package/{uuid}/{tree}",
    }
    jll = declarations(identity, read, include_download=sizes)
    return {
        "jll": checked_declaration(jll, jll_validator()),
        "provenance": {"tree_url": tree_url, "raw_base": raw_base, "files": observed, **({"blobs": blobs} if blobs else {})},
    }


def selective(entry, fetch=fetch_source, *, sizes=True):
    try:
        return _inspect(entry, fetch, sizes)
    except HTTPError as error:
        error.close()
        return {"reason": f"HTTP {error.code}"}
    except _Unavailable as error:
        return {"reason": str(error)}
    except (OSError, HTTPException):
        return {"reason": "Could not retrieve declaration metadata"}
    except (AttributeError, KeyError, ValueError, TypeError, RecursionError, ValidationError):
        return {"reason": "Invalid source identity or static declarations"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_tree", help="Full JLL source tree ID from projects/inputs.json")
    tree = parser.parse_args().source_tree
    entry = json.loads(Path("projects/inputs.json").read_text())["jlls"].get(tree)
    if not entry or entry["source_tree"] != tree:
        parser.error("Expected a pinned JLL source tree")
    result = selective(entry)
    print(json.dumps(result, sort_keys=True, indent=2))
    return int("reason" in result)


if __name__ == "__main__":
    raise SystemExit(main())
