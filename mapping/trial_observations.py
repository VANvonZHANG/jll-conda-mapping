"""Check that saved observations could have been emitted by the Julia probe."""

import re
from datetime import datetime

_REPORT = {"plan", "observed_at", "runs", "transfer"}
_ARM = {"status", "julia_version", "loaded_sha256", "output_sha256", "negative_rejected"}
OUTSIDE = "Outside the Linux x86-64 glibc target"
_STOPS = (OUTSIDE, "File differs from the static comparison", "Missing library input")
_SUFFIX = r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*"
_VERSION = re.compile(rf"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){{2}}(?:-{_SUFFIX})?(?:\+{_SUFFIX})?")
_SHA = re.compile("[a-f0-9]{64}")


def _valid_arm(row, expected):
    status = row["status"]
    if row.keys() != (_ARM if status == "ok" else _ARM | {"reason"}):
        return False
    reason = row.get("reason")
    version, loaded = row["julia_version"], row["loaded_sha256"]
    output, rejected = row["output_sha256"], row["negative_rejected"]
    if version is not None and not _VERSION.fullmatch(version):
        return False
    if loaded is not None and not _SHA.fullmatch(loaded):
        return False

    if output is None and rejected is None:
        if loaded is None:
            if version is None:
                return status == "unknown" and reason in (
                    "Julia probe timed out", "Julia or library unavailable", "Julia version unavailable")
            return status == "unknown" and reason == "Library or dependency unavailable"
        return version is not None and (status, reason) in (
            ("failed", "Library workload failed"), ("unknown", "Malformed probe output"))

    if version is None or loaded is None or not _SHA.fullmatch(output) or not isinstance(rejected, bool):
        return False
    if output != expected:
        return status == "failed" and reason == "Round trip changed the input"
    if not rejected:
        return status == "failed" and reason == "Malformed frame accepted"
    return status == "ok"


def validate(report):
    try:
        stamp = report["observed_at"]
        if datetime.fromisoformat(stamp).strftime("%Y-%m-%dT%H:%M:%SZ") != stamp:
            raise ValueError("Expected a UTC trial time to the second")
        runs = report["runs"]
        if "stopped" in report:
            if report.keys() != _REPORT | {"stopped"} or runs != {} or report["stopped"] not in _STOPS:
                raise ValueError("Invalid trial preflight stop")
            return
        if report.keys() != _REPORT or runs.keys() != {"native", "provider"}:
            raise ValueError("Expected exactly two trial arms")
        for side, row in runs.items():
            if not _valid_arm(row, report["plan"]["environment"]["input"]):
                raise ValueError(f"Invalid {side} observation")
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Malformed trial observations") from error
