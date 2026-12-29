"""Exercise the Julia probe against synthetic shared libraries only."""

import argparse
import hashlib
import subprocess
import tempfile
from pathlib import Path

from mapping.julia_probe import MESSAGE, probe

STUB = b"""
#include <string.h>
size_t ZSTD_compress(void *out, size_t cap, const void *in, size_t len, int level) {
    if (len > cap) return (size_t)-1;
    memcpy(out, in, len);
    return len;
}
size_t ZSTD_decompress(void *out, size_t cap, const void *in, size_t len) {
    if (len == 4) return ACCEPT_BAD_FRAME ? 0 : (size_t)-1;
    return ZSTD_compress(out, cap, in, len, 1);
}
unsigned ZSTD_isError(size_t size) { return size == (size_t)-1; }
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("julia", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as root:
        def build(name, *flags):
            path = Path(root) / name
            subprocess.run(["cc", "-shared", "-fPIC", "-x", "c", "-", "-o", path, *flags],
                           input=STUB, check=True)
            return path

        for accept_bad in (0, 1):
            library = build("fixture.so", f"-DACCEPT_BAD_FRAME={accept_bad}")
            row = probe(args.julia, library)
            assert row["loaded_sha256"] == hashlib.sha256(library.read_bytes()).hexdigest(), row
            assert row["output_sha256"] == hashlib.sha256(MESSAGE).hexdigest(), row
            assert row["negative_rejected"] == (not accept_bad), row
            assert row["status"] == ("failed" if accept_bad else "ok"), row
            print(row)
        dependency = build("libprobe_fixture.so", "-DACCEPT_BAD_FRAME=0")
        library = build("missing.so", "-DACCEPT_BAD_FRAME=0", "-Wl,--no-as-needed", f"-L{root}",
                        "-lprobe_fixture", "-Wl,-rpath,$ORIGIN")
        dependency.unlink()
        row = probe(args.julia, library)
        assert row["status"] == "unknown" and row["loaded_sha256"] is None and row["julia_version"], row
        print(row)


if __name__ == "__main__":
    main()
