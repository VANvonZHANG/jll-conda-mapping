"""Read declared paths for a locked Conda build without requesting its payload."""

import io
import json
import struct
import tarfile
import zipfile
from compression import zstd
from http.client import HTTPException, HTTPResponse, IncompleteRead
from typing import NamedTuple
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class Listing(NamedTuple):
    paths: dict[str, str]
    requests: int
    body_bytes: int


class Unchecked(NamedTuple):
    reason: str
    requests: int
    body_bytes: int


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _Ranges:
    def __init__(self, build, opener, meter):
        self.url = build["url"]
        self.size = build["size"]
        self.open = opener or build_opener(_NoRedirect()).open
        self.meter = meter
        self.requests = self.body_bytes = 0
        self.validators = None

    def _body(self, response, limit):
        incremental = self.meter and isinstance(response, HTTPResponse)
        data = bytearray()
        while len(data) < limit:
            if self.meter:
                self.meter.remaining()
            try:
                chunk = response.read1(limit - len(data)) if incremental else response.read(limit)
            except IncompleteRead as error:
                self._received(len(error.partial))
                raise
            self._received(len(chunk))
            if not incremental:
                return chunk
            if not chunk:
                break
            data.extend(chunk)
        return bytes(data)

    def _received(self, size):
        self.body_bytes += size
        if self.meter:
            self.meter.received(size)

    def read(self, start, stop):
        if not 0 <= start < stop <= self.size or stop - start == self.size:
            raise ValueError("Invalid metadata range")
        interval = f"{start}-{stop - 1}"
        headers = {"Range": f"bytes={interval}", "Accept-Encoding": "identity"}
        if self.validators:
            etag, modified = self.validators
            if etag and etag.startswith('"'):
                headers["If-Match"] = etag
            elif modified:
                headers["If-Unmodified-Since"] = modified
        length = stop - start
        timeout = self.meter.before_request(length + 1) if self.meter else 30
        self.requests += 1
        with self.open(Request(self.url, headers=headers), timeout=timeout) as response:
            fields = response.headers
            if (response.status != 206 or fields.get("Content-Range") != f"bytes {interval}/{self.size}"
                    or fields.get("Content-Encoding", "identity").lower() != "identity"
                    or fields.get("Content-Length", str(length)) != str(length)):
                raise ValueError("Expected exact HTTP range response")
            validators = fields.get("ETag"), fields.get("Last-Modified")
            if self.validators and self.validators != validators:
                raise ValueError("Archive validator changed")
            self.validators = validators
            data = self._body(response, length + 1)
            if len(data) != length:
                raise ValueError("Unexpected HTTP range length")
            return data


class _Windows(io.RawIOBase):
    def __init__(self, size, start, tail):
        self.size = size
        self.position = 0
        self.chunks = {start: tail}

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        self.position = (0, self.position, self.size)[whence] + offset
        return self.position

    def read(self, size=-1):
        stop = self.size if size < 0 else self.position + size
        for start, data in self.chunks.items():
            if start <= self.position <= stop <= start + len(data):
                offset = self.position - start
                self.position = stop
                return data[offset:stop - start]
        raise ValueError("ZIP read outside metadata")


def _directory(source, expected):
    names_size = sum(map(len, expected))
    footer = source.read(source.size - 22, source.size)
    signature, disk, first, count, total, length, start, comment = struct.unpack("<4s4H2IH", footer)
    extra_size = length - 3 * 46 - names_size
    if (signature != b"PK\x05\x06" or disk or first or count != 3 or total != 3 or comment
            or extra_size not in (0, 60) or start < 3 * 30 + names_size + extra_size
            or start + length != source.size - 22):
        raise ValueError("Unsupported ZIP directory")
    if extra_size:
        end = start + length
        suffix = source.read(end - 20, end)
        tag, width, size, packed = struct.unpack("<HHQQ", suffix)
        if (tag, width) != (1, 16) or size != packed:
            raise ValueError("Unsupported ZIP64 directory")
        directory = source.read(start, end - 20) + suffix
    else:
        directory = source.read(start, start + length)
    return _Windows(source.size, start, directory + footer), start, bool(extra_size)


def _info(source):
    filename = source.url.rsplit("/", 1)[1]
    if not filename.endswith(".conda"):
        raise ValueError("Unsupported archive format")
    stem = filename.removesuffix(".conda")
    name = f"info-{stem}.tar.zst"
    expected = {"metadata.json", name, f"pkg-{stem}.tar.zst"}
    windows, start, zip64 = _directory(source, expected)
    with zipfile.ZipFile(windows) as package:
        members = sorted(package.infolist(), key=lambda m: m.header_offset)
        if len(members) != 3 or {m.filename for m in members} != expected or members[0].header_offset:
            raise ValueError("Unexpected Conda archive members")
        ends = dict(zip(members, (members[1].header_offset, members[2].header_offset, start)))
        for member, end in ends.items():
            extra = end - member.header_offset - 30 - len(member.filename) - member.file_size
            expected_extra = struct.pack("<HHQQ", 1, 16, member.file_size, member.file_size) if zip64 else b""
            if (member.compress_type != zipfile.ZIP_STORED or member.flag_bits & ~0x800
                    or member.compress_size != member.file_size or member.orig_filename != member.filename
                    or member.extra != expected_extra or member.comment or extra not in (0, 20)
                    or (zip64 and extra != 20)):
                raise ValueError("Unsupported ZIP member layout")
        info = package.getinfo(name)
        if not 0 < info.file_size <= 8 * 1024 * 1024:
            raise ValueError("Invalid compressed info size")
        chunk = source.read(info.header_offset, ends[info])
        flags, method, crc, packed, size, nlen, xlen = struct.unpack_from("<HH4xIIIHH", chunk, 6)
        if (flags != info.flag_bits or method != info.compress_type or crc != info.CRC
                or nlen != len(name) or 30 + nlen + xlen + info.file_size != len(chunk)):
            raise ValueError("Inconsistent ZIP info header")
        if xlen == 20:
            extra = struct.unpack_from("<HHQQ", chunk, 30 + nlen)
            if (packed, size) != (0xffffffff, 0xffffffff) or extra != (1, 16, info.file_size, info.file_size):
                raise ValueError("Inconsistent ZIP64 info sizes")
        elif xlen or (packed, size) != (info.file_size, info.file_size):
            raise ValueError("Inconsistent ZIP info sizes")
        windows.chunks[info.header_offset] = chunk
        return package.read(info)


def valid_declaration(path, kind):
    return (isinstance(path, str) and path.isprintable() and "\\" not in path
            and all(part not in ("", ".", "..") for part in path.split("/"))
            and kind in ("hardlink", "softlink", "directory"))


def _paths(data):
    decoder = zstd.ZstdDecompressor(options={zstd.DecompressionParameter.window_log_max: 26})
    raw = decoder.decompress(data, max_length=64 * 1024 * 1024)
    if not decoder.eof or decoder.unused_data:
        raise ValueError("Incomplete or oversized info stream")
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:", stream=True) as archive:
        manifest = None
        for member in archive:
            if member.name != "info/paths.json":
                continue
            if manifest is not None or not member.isfile() or member.size > 16 * 1024 * 1024:
                raise ValueError("Invalid file manifest")
            manifest = json.load(archive.extractfile(member))
            if (not isinstance(manifest, dict) or type(manifest.get("paths_version")) is not int
                    or manifest["paths_version"] != 1 or not isinstance(manifest.get("paths"), list)):
                raise ValueError("Unsupported file manifest")
        if len(raw) - archive.offset < 1024 or any(memoryview(raw)[archive.offset:]):
            raise ValueError("Invalid info tar ending")
    if manifest is None:
        raise ValueError("Missing file manifest")
    paths = {}
    for item in manifest["paths"]:
        if not isinstance(item, dict):
            raise ValueError("Invalid manifest entry")
        path = item.get("_path")
        kind = item.get("path_type", "hardlink")
        if not valid_declaration(path, kind) or path in paths:
            raise ValueError("Invalid declared path or type")
        paths[path] = kind
    return paths


def inspect_build(build, *, opener=None, meter=None):
    source = _Ranges(build, opener, meter)
    try:
        paths = _paths(_info(source))
    except HTTPError as error:
        error.close()
        return Unchecked(f"HTTP {error.code}", source.requests, source.body_bytes)
    except (OSError, EOFError, HTTPException, ValueError, NotImplementedError, zipfile.BadZipFile,
            struct.error, tarfile.TarError, zstd.ZstdError, RecursionError) as error:
        return Unchecked(str(error) or type(error).__name__, source.requests, source.body_bytes)
    return Listing(paths, source.requests, source.body_bytes)
