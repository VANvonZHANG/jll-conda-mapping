import io
import json
import unittest

from mapping.repodata import summarize


class Stream:
    def __init__(self, data):
        self.buffer = io.BytesIO(data)

    def read(self, size):
        if size < 0:
            raise AssertionError("Unexpected unbounded read")
        return self.buffer.read(min(size, 31))


def index():
    return {
        "info": {"subdir": "linux-64"}, "repodata_version": 1,
        "packages": {}, "packages.conda": {}, "removed": [],
    }


def add(data, build, *, fmt="conda", name="my-demo", version="1.0"):
    filename = f"{name}-{version}-{build}.{fmt}"
    table = data["packages.conda" if fmt == "conda" else "packages"]
    table[filename] = {
        "name": name, "build": build, "version": version, "size": 42,
        "subdir": "linux-64", "sha256": "f" * 64, "depends": ["libx >=2"],
    }
    return table[filename]


def read(data):
    return summarize(Stream(json.dumps(data).encode()))


class Repodata(unittest.TestCase):
    def test_count_build_variants_across_formats_and_exact_versions(self):
        data = index()
        add(data, "py311* *_0")
        add(data, "a_0")
        add(data, "a_0", fmt="tar.bz2")
        add(data, "b_0", fmt="tar.bz2")
        add(data, "a_0", version="1.0.0")
        add(data, "a_0", name="another")
        result = read(data)
        self.assertEqual(result["releases"], {
            "my-demo": {"1.0": [1, 1, 1], "1.0.0": [1, 0, 0]}, "another": {"1.0": [1, 0, 0]},
        })
        self.assertEqual(result["formats"]["conda"]["rows"], 4)
        self.assertEqual(result["formats"]["tar.bz2"]["rows"], 2)
        self.assertEqual(read(dict(reversed(data.items()))), result)

    def test_exclusions_are_filename_specific_and_removed_takes_precedence(self):
        data = index()
        add(data, "both")["revoked"] = True
        add(data, "both", fmt="tar.bz2")
        add(data, "bad1")["depends"] = ["package_has_been_revoked >=1"]
        add(data, "bad2")["depends"] = ["package_has_been_revoked"]
        add(data, "bad3")["revoked"] = True
        add(data, "bad4")["depends"] = ["package_has_been_revoked>=1"]
        add(data, "good")["depends"] = ["package_has_been_revoked_extra"]
        data["removed"] = ["my-demo-1.0-both.conda", "gone-1-x.conda", "gone-1-x.conda"]
        result = read(data)
        self.assertEqual(result["releases"], {"my-demo": {"1.0": [1, 1, 0]}})
        self.assertEqual(result["formats"]["conda"], {
            "rows": 6, "removed": 2, "removed_rows": 1, "revoked": 4,
            "missing_sha256": 0, "missing_size": 0, "incomplete": 0, "known_archive_bytes": 42,
        })
        self.assertEqual(read(dict(reversed(data.items()))), result)

    def test_incomplete_archives_count_once_even_when_both_fields_are_missing(self):
        data = index()
        del add(data, "x")["sha256"]
        del add(data, "y")["size"]
        z = add(data, "z")
        del z["sha256"], z["size"]
        result = read(data)
        self.assertEqual(result["releases"]["my-demo"]["1.0"], [3, 0, 0])
        self.assertEqual(result["formats"]["conda"], {
            "rows": 3, "removed": 0, "removed_rows": 0, "revoked": 0,
            "missing_sha256": 2, "missing_size": 2, "incomplete": 3, "known_archive_bytes": 42,
        })

    def test_invalid_identity_or_present_but_damaged_fields_stop_the_census(self):
        for field, value in [
            ("name", "other"), ("version", "2"), ("build", "other"), ("subdir", "noarch"),
            ("size", None), ("size", True), ("size", 0), ("size", -1), ("size", 2.0),
            ("sha256", None), ("sha256", "q" * 64), ("sha256", "abc"),
            ("revoked", 1), ("depends", {}), ("depends", [1]), ("depends", [""]),
        ]:
            data = index()
            add(data, "demo")[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                read(data)
        data = index()
        add(data, "demo")
        data["packages"], data["packages.conda"] = data["packages.conda"], {}
        with self.assertRaises(ValueError):
            read(data)

    def test_reject_truncated_or_ambiguous_json(self):
        data = index()
        add(data, "x")
        raw = json.dumps(data).encode()
        for blob in (
            b"", raw[:-1], raw + b"{}", raw + b"!", b'{"info":{},' + raw[1:],
            raw.replace(b'"build":', b'"build":"x","build":'),
            raw.replace(b'"my-demo-1.0-x.conda":', b'"my-demo-1.0-x.conda":' +
                        json.dumps(data["packages.conda"]["my-demo-1.0-x.conda"]).encode() +
                        b',"my-demo-1.0-x.conda":'),
        ):
            with self.subTest(blob=blob), self.assertRaises(ValueError):
                summarize(Stream(blob))

    def test_invalid_or_incomplete_sections(self):
        for field in index():
            data = index()
            del data[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                read(data)
        for field, value in [
            ("info", {"subdir": "noarch"}), ("repodata_version", True), ("repodata_version", 2),
            ("packages.conda", []), ("packages", None), ("removed", {}), ("removed", [None]),
            ("removed", ["../bad-1-x.tar.bz2"]), ("packages.new", {}),
        ]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                read({**index(), field: value})
