import re
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .julia import check_source, read_tree
from .registry import jll_validator


class ReleaseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if newurl.startswith("https://release-assets.githubusercontent.com/"):
            return Request(newurl, headers=req.headers, method="HEAD")


def _archive_size(url):
    request = Request(url, method="HEAD", headers={"User-Agent": "jll-conda-mapping/0.2"})
    opener = build_opener(ReleaseRedirect())
    for attempt in range(3):
        try:
            with opener.open(request, timeout=20) as response:
                size = response.headers.get("Content-Length", "")
                if response.status == 200 and size.isdecimal() and int(size) > 0:
                    return int(size)
                return None
        except (HTTPException, OSError) as error:
            if isinstance(error, HTTPError):
                error.close()
            if attempt < 2:
                time.sleep(2 ** attempt)
    return None


def _archive(name, source):
    if not isinstance(source, dict):
        return None
    url, digest = source.get("url"), source.get("sha256")
    if not isinstance(url, str) or not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
        return None
    release = re.fullmatch(
        r"https://github\.com/JuliaBinaryWrappers/([A-Za-z0-9_]+_jll)\.jl/releases/download/"
        r"[\w+-][\w.+-]*/[\w+-][\w.+-]*\.tar\.gz", url,
    )
    if release and release[1] == name:
        return {"url": url, "sha256": digest, "bytes": _archive_size(url)}


def checked_declaration(jll, validator):
    source = jll.pop("download", None)
    check_source(jll["uuid"], jll)
    validator.validate(jll)
    if "unresolved" not in jll and (archive := _archive(jll["name"], source)):
        jll["archive"] = archive
    return jll


def declarations(packages, fetch):
    validator = jll_validator()

    def inspect(entry):
        jll = read_tree(entry["uuid"], entry, fetch, include_download=True)
        return entry["source_tree"], checked_declaration(jll, validator)

    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(pool.map(inspect, packages.values()))
