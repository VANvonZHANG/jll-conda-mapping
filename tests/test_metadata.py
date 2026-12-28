import hashlib
import io
import json
import struct
import tarfile
import unittest
import zipfile
from unittest.mock import Mock

from mapping.metadata import Listing, Unchecked, inspect_build


URL = "https://conda.anaconda.org/conda-forge/linux-64/demo-1-x_0.conda"
PAYLOAD = b"never request this package content" * 256
PATHS = [{"_path": "bin/demo"}, {"_path": "lib/alias", "path_type": "softlink"}]


def archive(paths=PATHS, *, info_first=False, comment=b"", corrupt_crc=False, duplicate=False,
            zip64_directory=False):
    entries = [{"sha256": "a" * 64, "size_in_bytes": 9, **p} for p in paths]
    content = json.dumps({"paths_version": 1, "paths": entries}).encode()
    info = io.BytesIO()
    with tarfile.open(fileobj=info, mode="w:zst") as tar:
        member = tarfile.TarInfo("info/paths.json")
        if duplicate:
            member.size = 4
            tar.addfile(member, io.BytesIO(b"null"))
        member.size = len(content)
        tar.addfile(member, io.BytesIO(content))

    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as package:
        package.comment = comment
        with package.open("metadata.json", "w", force_zip64=zip64_directory) as stream:
            stream.write(b'{"conda_pkg_format_version": 2}')
        for part in (["info", "pkg"] if info_first else ["pkg", "info"]):
            name = f"{part}-demo-1-x_0.tar.zst"
            with package.open(name, "w", force_zip64=True) as stream:
                stream.write(info.getvalue() if part == "info" else PAYLOAD)
            if part == "info" and corrupt_crc:
                package.getinfo(name).CRC ^= 1
        if zip64_directory:
            for record in package.infolist():
                record.extra = struct.pack("<HHQQ", 1, 16, record.file_size, record.file_size)
    return data.getvalue()


class MetadataReads(unittest.TestCase):
    def inspect(self, data, *, status=206, headers=None, truncate=False, changed=False):
        payload_start = data.index(PAYLOAD)
        requests = []

        def serve(request, timeout):
            self.assertEqual(request.full_url, URL)
            self.assertEqual(request.get_header("Accept-encoding"), "identity")
            interval = request.get_header("Range")
            self.assertRegex(interval, r"^bytes=\d+-\d+$")
            start, end = map(int, interval[6:].split("-"))
            self.assertTrue(0 <= start <= end < len(data))
            self.assertTrue(end < payload_start or start >= payload_start + len(PAYLOAD))
            body = data[start:end + 1]
            requests.append(len(body))
            response = io.BytesIO(body[:-1] if truncate else body)
            response.status = status
            response.headers = {
                "Content-Range": f"bytes {start}-{end}/{len(data)}",
                "Content-Length": str(len(body)), "ETag": '"test"', **(headers or {}),
            }
            if changed and len(requests) > 1:
                self.assertEqual(request.get_header("If-match"), '"test"')
                response.headers["ETag"] = '"replaced"'
            if status == 200:
                response.read = Mock(side_effect=AssertionError("Read an ignored range"))
            return response

        build = {"url": URL, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        result = inspect_build(build, opener=serve)
        self.assertEqual(result.requests, len(requests))
        if isinstance(result, Listing):
            self.assertEqual(result.body_bytes, sum(requests))
        else:
            self.assertIsInstance(result, Unchecked)
            self.assertTrue(result.reason)
        return result

    def test_declared_paths_skip_payload_in_both_member_orders(self):
        for first in (True, False):
            with self.subTest(info_first=first):
                result = self.inspect(archive(info_first=first))
                self.assertIsInstance(result, Listing)
                self.assertEqual(result.paths, {"bin/demo": "hardlink", "lib/alias": "softlink"})

    def test_zip64_directory_and_misleading_size(self):
        result = self.inspect(archive(zip64_directory=True))
        self.assertIsInstance(result, Listing)
        self.assertEqual(result.paths["lib/alias"], "softlink")
        data = bytearray(archive(info_first=True))
        length, start = struct.unpack_from("<II", data, len(data) - 10)
        struct.pack_into("<II", data, len(data) - 10, length + 60, start - 60)
        self.assertIsInstance(self.inspect(data), Unchecked)

    def test_ignored_range_does_not_read_body_or_retry(self):
        result = self.inspect(archive(), status=200)
        self.assertIsInstance(result, Unchecked)
        self.assertEqual((result.requests, result.body_bytes), (1, 0))

    def test_changed_archive_stops_before_combining_ranges(self):
        result = self.inspect(archive(), changed=True)
        self.assertIsInstance(result, Unchecked)
        self.assertEqual(result.requests, 2)

    def test_bad_partial_response_stops_collection(self):
        data = archive()
        for change in (
            {"headers": {"Content-Range": f"bytes 0-21/{len(data)}"}},
            {"headers": {"Content-Range": f"bytes {len(data)-22}-{len(data)-1}/{len(data)+1}"}},
            {"headers": {"Content-Length": "23"}},
            {"headers": {"Content-Encoding": "gzip"}},
            {"truncate": True},
        ):
            with self.subTest(change=change):
                result = self.inspect(data, **change)
                self.assertIsInstance(result, Unchecked)
                self.assertEqual(result.requests, 1)

    def test_corrupt_directory_or_info_and_unsupported_layout(self):
        data = archive()
        for bad in (data.replace(b"PK\x01\x02", b"bad!", 1), archive(corrupt_crc=True),
                    archive(comment=b"comment")):
            self.assertIsInstance(self.inspect(bad), Unchecked)

    def test_invalid_spans_are_rejected_before_reading_payload(self):
        data = bytearray(archive())
        struct.pack_into("<II", data, len(data) - 10, len(data) - 22, 0)
        self.assertEqual(self.inspect(data).requests, 1)
        data = bytearray(archive())
        offset = data.rfind(b"PK\x01\x02") + 42
        start, = struct.unpack_from("<I", data, offset)
        struct.pack_into("<I", data, offset, start - 1)
        self.assertEqual(self.inspect(data).requests, 2)

    def test_reject_inconsistent_info_headers(self):
        data = archive()
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            info = package.getinfo("info-demo-1-x_0.tar.zst")
        for position in (6, 30 + len(info.filename) + 4):
            damaged = bytearray(data)
            damaged[info.header_offset + position] ^= 1
            with self.subTest(position=position):
                self.assertIsInstance(self.inspect(damaged), Unchecked)

    def test_repeated_manifest_is_invalid_even_if_the_first_is_null(self):
        self.assertIsInstance(self.inspect(archive(duplicate=True)), Unchecked)

    def test_invalid_manifest_does_not_report_partial_results(self):
        for invalid in ({"_path": "../escape"}, {"_path": "/absolute"}, PATHS[0],
                        {"_path": "bin/bad", "path_type": "unknown"}):
            with self.subTest(invalid=invalid):
                self.assertIsInstance(self.inspect(archive([*PATHS, invalid])), Unchecked)

    def test_legacy_format_makes_no_request(self):
        build = {"url": URL.replace(".conda", ".tar.bz2", 1), "size": 100, "sha256": "a" * 64}
        result = inspect_build(build, opener=Mock(side_effect=AssertionError("Unexpected download")))
        self.assertIsInstance(result, Unchecked)
        self.assertEqual((result.requests, result.body_bytes), (0, 0))
