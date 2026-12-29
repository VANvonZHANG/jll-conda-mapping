"""Plan a local libzstd comparison. Only --execute starts Julia."""

import argparse
import hashlib
import platform
from datetime import UTC, datetime
from pathlib import Path

from . import exact, julia_probe, review_cache, trial_observations
from .evidence import digest, load_evidence
from .publish import encode
from .refresh import read_json

SIDES = ("native", "provider")
RECEIPT_SHA256 = "dd85397b9cde01db8934651cd263d7445e996223bcb653c6dd43b6d74ed784da"


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def workload():
    return {
        "runner": file_hash(Path(julia_probe.__file__)), "caller": file_hash(julia_probe.SCRIPT),
        "input": hashlib.sha256(julia_probe.MESSAGE).hexdigest(),
    }


def environment(julia):
    binary = julia.resolve(strict=True)
    root = binary.parent.parent
    return {
        "system": platform.system(), "machine": platform.machine(), "libc": list(platform.libc_ver()),
        "julia": {"executable": file_hash(binary), "libjulia": file_hash(root / "lib/libjulia.so"),
                  "sysimage": file_hash(root / "lib/julia/sys.so")},
        **workload(),
    }


def plan(pair, env):
    product, = pair["scope"]["products"]
    if product["name"] != "libzstd" or pair["assessment"]["status"] != "Verified":
        raise ValueError("Expected a verified static libzstd comparison")
    sha = product["build"]["sha256"]
    locked = read_json("projects/inputs.json")["builds"].get(sha, {})
    return {
        "provider_archive_bytes": locked.get("size"),
        "binding": pair["binding_sha256"], "environment": env,
        "files": {side: pair["report"][side]["file_sha256"] for side in SIDES},
        "workload": "Zstd level 1 round trip and malformed frame rejection",
    }


def supported(env):
    return (env["system"], env["machine"], env["libc"][0]) == ("Linux", "x86_64", "glibc")


def verdict(spec, runs):
    if set(runs) != set(SIDES) or not supported(spec["environment"]):
        return "Unknown"
    native, provider = (runs[side] for side in SIDES)
    for side, row in runs.items():
        if row["status"] not in ("ok", "failed") or row["loaded_sha256"] != spec["files"][side]:
            return "Unknown"
    if not native["julia_version"] or native["julia_version"] != provider["julia_version"]:
        return "Unknown"

    def passed(row):
        return (row["status"] == "ok" and row["output_sha256"] == spec["environment"]["input"]
                and row["negative_rejected"] is True)

    if not passed(native):
        return "Unknown"
    return "Verified" if passed(provider) else "Incompatible"


def summarize(pair, spec, runs, observed_at, *, stopped=None):
    status = verdict(spec, runs)
    report = {"plan": spec, "runs": runs, "observed_at": observed_at,
              "transfer": {"reader_requests": 0, "body_bytes": 0, "savings_bytes": None}}
    if stopped:
        if runs:
            raise ValueError("Unexpected observations after preflight stop")
        report["stopped"] = stopped
    result = {"status": status, "report": report, "report_sha256": digest(report), "approval": "unchecked"}
    if status == "Unknown":
        return result
    env = spec["environment"]
    runtime = {
        "julia_distribution": "Julia " + runs["native"]["julia_version"],
        "julia_build": digest(env["julia"]), "environment": digest(env),
        "caller": "zstd_probe.jl " + env["caller"], "workload": spec["workload"],
    }
    finding = {
        "scope": pair["scope"], "runtime": runtime, "check": "runtime",
        "method": "isolated-julia-libzstd-round-trip", "observed_at": observed_at,
        "result": "pass" if status == "Verified" else "fail",
        "reason": "Both arms passed" if status == "Verified" else "Only the native arm passed",
        "sources": [pair["report"][side]["url"] for side in SIDES], "report_sha256": digest(report),
    }
    load_evidence({"format": 1, "findings": [finding]})
    return {**result, "finding": finding}


def execute(pair, spec, julia, libraries, expected):
    env = spec["environment"]
    if digest(spec) != expected or spec != plan(pair, environment(julia)):
        raise ValueError("Trial plan changed")

    def stop(reason):
        return summarize(pair, spec, {}, datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), stopped=reason)

    if not supported(env):
        return stop(trial_observations.OUTSIDE)
    try:
        if any(file_hash(libraries[s]) != spec["files"][s] for s in SIDES):
            return stop("File differs from the static comparison")
    except OSError:
        return stop("Missing library input")
    runs = {side: julia_probe.probe(julia, libraries[side]) for side in SIDES}
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return summarize(pair, spec, runs, stamp)


def replay(pair, spec, saved):
    try:
        report = saved["report"]
        trial_observations.validate(report)
        outside = not supported(spec["environment"])
        if outside != (report.get("stopped") == trial_observations.OUTSIDE):
            raise ValueError("Trial observations contradict the target platform")
        result = summarize(pair, spec, report["runs"], report["observed_at"], stopped=report.get("stopped"))
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Expected a complete trial report") from error
    if encode(result) != encode(saved):
        raise ValueError("Trial differs from the pinned inputs or observations")
    return result


def recorded(pair, saved, receipt):
    if digest(receipt) != RECEIPT_SHA256:
        raise ValueError("Trial differs from the recorded acquisition")
    if not isinstance(saved, dict) or digest(saved.get("report")) != receipt["report_sha256"]:
        raise ValueError("Recorded report changed")
    env = saved["report"]["plan"]["environment"]
    spec = plan(pair, {**env, **workload()})
    result = replay(pair, spec, saved)
    archives = receipt["archives"]
    sizes = {side: archives[side]["body_bytes"] for side in SIDES}
    if (any(archives[s]["sha256"] != pair["report"][s]["sha256"] for s in SIDES)
            or sizes["provider"] != spec["provider_archive_bytes"]):
        raise ValueError("Archive receipt differs from the static comparison or lock")
    return {
        "recorded_status": result["status"], "report_sha256": result["report_sha256"],
        "archive_body_bytes": sizes, "total_archive_body_bytes": sum(sizes.values()),
        "savings_bytes": None, "local_environment": "unchecked", "approval": "unchecked",
    }


def decision(pair, result, cache, policy, snapshot, approval, now):
    review = review_cache.inspect(cache, snapshot, approval, policy, now)
    if not review["approved"]:
        return review["status"]
    if result["status"] != "Verified":
        return "Unknown"
    finding = result["finding"]
    signed = review["approval"]
    required = {digest(row) for row in [*pair["findings"], finding]}
    if (signed["scope"] != pair["scope"] or signed["runtime"] != finding["runtime"]
            or not required <= set(signed["evidence"])):
        return "Unknown"
    return "Approved"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--julia", type=Path, help="Path to a local Julia distribution's bin/julia")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true")
    mode.add_argument("--replay", type=Path)
    mode.add_argument("--recorded", action="store_true", help="Check the published trial offline without Julia")
    parser.add_argument("--native", type=Path)
    parser.add_argument("--provider", type=Path)
    parser.add_argument("--expect", help="Reviewed plan digest")
    parser.add_argument("--review", nargs=4, metavar=("CACHE", "POLICY", "SNAPSHOT", "APPROVAL"))
    args = parser.parse_args()
    if args.recorded and (args.julia or args.review):
        parser.error("--recorded cannot check a local Julia installation or review")
    inputs = (args.native, args.provider, args.expect)
    if (args.execute and not all(inputs) or not args.execute and any(inputs)
            or args.review and not args.replay or (args.execute or args.replay) and not args.julia):
        parser.error("Execution needs --julia, --native, --provider and --expect. Review needs --replay and --julia.")
    pair, = [p for p in exact.pairs().values() if p["scope"]["products"][0]["name"] == "libzstd"
             and p["assessment"]["status"] == "Verified"]
    if args.recorded:
        result = recorded(pair, read_json("qualification/trial/result.json"),
                          read_json("qualification/trial/receipt.json"))
    elif not args.julia:
        result = {"status": "Unknown", "reason": "No trial requested", "binding": pair["binding_sha256"]}
    else:
        try:
            spec = plan(pair, environment(args.julia))
        except OSError:
            print(encode({"status": "Unknown", "reason": "Julia distribution unavailable"}).decode(), end="")
            return
        if args.execute:
            result = execute(pair, spec, args.julia, dict(native=args.native, provider=args.provider), args.expect)
        elif args.replay:
            result = replay(pair, spec, read_json(args.replay))
            if args.review:
                cache, policy, snapshot, approval = args.review
                result["approval"] = decision(pair, result, cache, read_json(policy), snapshot, approval,
                                              datetime.now(UTC))
        else:
            result = {"status": "Unknown", "plan": spec, "plan_sha256": digest(spec)}
    print(encode(result).decode(), end="")


if __name__ == "__main__":
    main()
