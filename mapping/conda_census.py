"""Count the full conda-forge linux-64 index without opening package archives."""

import argparse
import hashlib
import io
import json
import re
from compression import zstd
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .publish import encode
from .refresh import stage
from .repodata import summarize

ROOT = Path("census/linux-64")
URL = "https://conda.anaconda.org/conda-forge/linux-64/repodata.json.zst"
MAX_BODY = 128 * 1024**2
MAX_JSON = 1024**3
COLUMNS = ["conda_only", "tar_bz2_only", "both"]
FIELDS = {"rows", "removed", "removed_rows", "revoked", "missing_sha256", "missing_size",
          "incomplete", "known_archive_bytes"}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _Index:
    def __init__(self, stream):
        self.stream = stream
        self.size = 0
        self.digest = hashlib.sha256()
        self.failure = None

    def read(self, size):
        if self.failure:
            return b""
        try:
            data = self.stream.read(min(size, MAX_JSON - self.size + 1))
        except (EOFError, zstd.ZstdError) as error:
            self.failure = error
            return b""
        self.size += len(data)
        if self.size > MAX_JSON:
            self.failure = ValueError("Expanded index exceeds size limit")
            return b""
        self.digest.update(data)
        return data


def fetch_index():
    request = Request(URL, headers={"Accept-Encoding": "identity", "User-Agent": "jll-conda-mapping/0.3"})
    with build_opener(_NoRedirect()).open(request, timeout=90) as response:
        if response.status != 200 or response.headers.get("Content-Encoding", "identity") != "identity":
            raise ValueError("Expected a complete compressed index")
        length = response.headers.get("Content-Length")
        if length is not None and not 0 < int(length) <= MAX_BODY:
            raise ValueError("Invalid index length")
        body = response.read(MAX_BODY + 1)
        if len(body) > MAX_BODY or (length is not None and len(body) != int(length)):
            raise ValueError("Unexpected index length")
    return body


def collect(expected=None, *, archives=None, index_path=None):
    if index_path is None:
        body = fetch_index()
    else:
        if not expected or not index_path.is_file() or index_path.stat().st_size > MAX_BODY:
            raise ValueError("A local index requires its expected digest and a bounded file")
        with index_path.open("rb") as stream:
            body = stream.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            raise ValueError("Index exceeds size limit")
    digest = hashlib.sha256(body).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError("The index differs from the expected SHA-256")
    with zstd.open(io.BytesIO(body)) as stream:
        index = _Index(stream)
        try:
            summary = summarize(index, archives=archives)
        finally:
            if index.failure:
                raise index.failure from None
    source = {
        "url": URL, "label": "main", "subdir": "linux-64", "repodata_version": 1,
        "body_bytes": len(body), "body_sha256": digest, "json_bytes": index.size,
        "json_sha256": index.digest.hexdigest(),
    }
    return {"source": source, "formats": summary["formats"], "columns": COLUMNS}, summary["releases"]


def _check_source(source):
    if (not isinstance(source, dict) or source.keys() != {"url", "label", "subdir", "repodata_version", "body_bytes", "body_sha256",
                          "json_bytes", "json_sha256"} or source["url"] != URL or source["label"] != "main"
            or source["subdir"] != "linux-64" or type(source["repodata_version"]) is not int
            or source["repodata_version"] != 1):
        raise ValueError("Unexpected census source")
    for kind, limit in (("body", MAX_BODY), ("json", MAX_JSON)):
        size = source[kind + "_bytes"]
        if (type(size) is not int or not 0 < size <= limit
                or not isinstance(source[kind + "_sha256"], str)
                or not re.fullmatch("[a-f0-9]{64}", source[kind + "_sha256"])):
            raise ValueError("Invalid index provenance")


def _format(stats, active):
    if not isinstance(stats, dict) or stats.keys() != FIELDS or any(type(n) is not int or n < 0 for n in stats.values()):
        raise ValueError("Invalid archive counts")
    missing = stats["missing_size"], stats["missing_sha256"]
    if (stats["rows"] != active + stats["removed_rows"] + stats["revoked"]
            or stats["removed_rows"] > stats["removed"]
            or not max(missing) <= stats["incomplete"] <= min(active, sum(missing))
            or stats["known_archive_bytes"] < active - stats["missing_size"]
            or active == stats["missing_size"] and stats["known_archive_bytes"]):
        raise ValueError("Inconsistent archive counts")
    return {**stats, "listed": active, "removed_only": stats["removed"] - stats["removed_rows"]}


def report(metadata, releases):
    if (not isinstance(metadata, dict) or metadata.keys() != {"source", "formats", "columns"}
            or metadata["columns"] != COLUMNS or not isinstance(metadata["formats"], dict)
            or metadata["formats"].keys() != {"conda", "tar.bz2"}
            or not isinstance(releases, dict) or not releases):
        raise ValueError("Invalid census inputs")
    _check_source(metadata["source"])
    modern = legacy = both = versions = 0
    for name, rows in releases.items():
        if not re.fullmatch("[a-z0-9_.-]+", name) or not isinstance(rows, dict) or not rows:
            raise ValueError("Invalid package group")
        for version, counts in rows.items():
            if (not re.fullmatch("[A-Za-z0-9_.+!]+", version) or not isinstance(counts, list) or len(counts) != 3
                    or any(type(n) is not int or n < 0 for n in counts) or not any(counts)):
                raise ValueError("Invalid variant counts")
            versions += 1
            modern += counts[0]
            legacy += counts[1]
            both += counts[2]
    return {
        "format": 1, "names": len(releases), "name_versions": versions,
        "variants": modern + legacy + both, "dual_format_variants": both,
        "listed_archives": modern + legacy + 2 * both,
        "formats": {"conda": _format(metadata["formats"]["conda"], modern + both),
                    "tar.bz2": _format(metadata["formats"]["tar.bz2"], legacy + both)},
        "index_requests": 1, "package_requests": 0, "manifests_read": 0,
        "file_coverage": "unchecked", "approval": "unchecked",
    }


def snapshot(metadata, releases):
    counts = report(metadata, releases)
    lines = [json.dumps(name) + ":" + json.dumps(rows, sort_keys=True, separators=(",", ":"))
             for name, rows in sorted(releases.items())]
    files = {"source.json": encode(metadata), "releases.json": ("{\n" + ",\n".join(lines) + "\n}\n").encode()}
    counts["sha256"] = {name: hashlib.sha256(blob).hexdigest() for name, blob in files.items()}
    return {**files, "report.json": encode(counts)}


def replay(root):
    names = {"source.json", "releases.json", "report.json"}
    if root.is_symlink() or not root.is_dir() or {p.name for p in root.iterdir()} != names:
        raise ValueError("Expected exactly three census files")
    if any((root / name).is_symlink() or not (root / name).is_file() for name in names):
        raise ValueError("Expected regular census files")
    metadata = json.loads((root / "source.json").read_bytes())
    releases = json.loads((root / "releases.json").read_bytes())
    files = snapshot(metadata, releases)
    if any((root / name).read_bytes() != data for name, data in files.items()):
        raise ValueError("Census differs from offline replay")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--collect", type=Path, metavar="DEST", help="Read the full index and stage a new census")
    mode.add_argument("--replay", type=Path, default=ROOT, metavar="DIR", help="Check a local census offline")
    parser.add_argument("--expect-sha256", help="Require this compressed index SHA-256 during collection")
    args = parser.parse_args()
    if args.expect_sha256 is not None and (not args.collect or not re.fullmatch("[a-f0-9]{64}", args.expect_sha256)):
        parser.error("--expect-sha256 requires --collect and a lowercase SHA-256")
    if args.collect:
        files = snapshot(*collect(args.expect_sha256))
        stage(args.collect, files)
    else:
        files = replay(args.replay)
    print(files["report.json"].decode(), end="")


if __name__ == "__main__":
    main()
