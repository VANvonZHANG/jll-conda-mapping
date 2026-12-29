"""Run one explicit library probe in a fresh Julia process."""

import hashlib
import re
import subprocess
import tempfile
from pathlib import Path

MESSAGE = b"JLL library round trip. " * 16
SCRIPT = Path(__file__).with_name("zstd_probe.jl").resolve()


def probe(julia: Path, library: Path) -> dict:
    result = dict(status="unknown", loaded_sha256=None, output_sha256=None,
                  negative_rejected=None, julia_version=None)
    with tempfile.TemporaryDirectory() as root:
        env = {"HOME": root, "TMPDIR": root, "JULIA_DEPOT_PATH": root,
               "JULIA_LOAD_PATH": "@stdlib", "JULIA_PKG_OFFLINE": "true"}
        try:
            run = subprocess.run(
                [julia.resolve(strict=True), "--startup-file=no", "--history-file=no", "--threads=1",
                 "--compiled-modules=no", f"--project={root}", SCRIPT, library.resolve(strict=True),
                 MESSAGE.decode("ascii")],
                cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=30,
            )
        except subprocess.TimeoutExpired:
            return dict(result, reason="Julia probe timed out")
        except OSError:
            return dict(result, reason="Julia or library unavailable")

    lines = run.stdout.splitlines()
    if not lines or not re.fullmatch(rb"[0-9]+[.][0-9]+[.][0-9]+[a-zA-Z0-9.+-]*", lines[0]):
        return dict(result, reason="Julia version unavailable")
    result["julia_version"] = lines[0].decode("ascii")
    if len(lines) < 2 or not re.fullmatch(rb"[a-f0-9]{64}", lines[1]):
        return dict(result, reason="Library or dependency unavailable")
    result["loaded_sha256"] = lines[1].decode("ascii")
    if run.returncode:
        return dict(result, status="failed", reason="Library workload failed")
    if len(lines) != 4 or not re.fullmatch(rb"[a-f0-9]{64}", lines[2]) or lines[3] not in (b"true", b"false"):
        return dict(result, reason="Malformed probe output")
    result.update(output_sha256=lines[2].decode("ascii"), negative_rejected=lines[3] == b"true")
    if result["output_sha256"] != hashlib.sha256(MESSAGE).hexdigest():
        return dict(result, status="failed", reason="Round trip changed the input")
    if not result["negative_rejected"]:
        return dict(result, status="failed", reason="Malformed frame accepted")
    return dict(result, status="ok")
