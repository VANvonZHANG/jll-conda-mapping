"""Sample selected archives and replay the cost of serial metadata reads."""

import resource
import time
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import islice, zip_longest
from pathlib import Path

from .metadata import Listing
from .meter import BudgetStop
from .observations import reason

LIMITS = {"requests": 180, "body_bytes": 16 * 1024**2, "seconds": 180, "storage_bytes": 32 * 1024**2}
COSTS = ("requests", "body_bytes", "storage_bytes")


def _strata(builds):
    dates = sorted(b["timestamp"] for b in builds.values() if b["timestamp"] is not None)
    cutoff = dates[len(dates) // 2] if dates else None
    variants = defaultdict(set)
    for b in builds.values():
        variants[b["name"], b["version"]].add(b["build"])

    groups = defaultdict(list)
    for digest, b in builds.items():
        fmt = "conda" if b["url"].endswith(".conda") else "tar.bz2"
        age = "unknown" if b["timestamp"] is None else "older" if b["timestamp"] < cutoff else "newer"
        size = "small" if b["size"] < 1024**2 else "large"
        count = "single" if len(variants[b["name"], b["version"]]) == 1 else "multiple"
        groups[f"{fmt}/{age}/{size}/{count}"].append(digest)
    return cutoff, groups


def _draw(groups):
    labels = sorted(groups)
    rounds = zip_longest(*(sorted(groups[label]) for label in labels))
    choices = ((pin, label) for row in rounds for label, pin in zip(labels, row) if pin)
    return dict(islice(choices, 32))


def sample(builds):
    return _draw(_strata(builds)[1])


def measure(builds, cache: Path, meter):
    limits = meter.limits()
    _check_limits(limits)
    if any(meter.cost().values()):
        raise ValueError("A pilot pass requires a fresh meter")
    start = time.monotonic_ns()
    rows = {}
    stopped = None
    for digest in sample(builds):
        build = builds[digest]
        if build["url"].endswith(".tar.bz2"):
            rows[digest] = {"status": "unsupported", "paths": None, "hit": False, **dict.fromkeys(COSTS, 0)}
            continue
        before = meter.cost()
        try:
            result, hit = meter.read(build, cache)
        except BudgetStop as error:
            if str(error) not in LIMITS:
                raise ValueError("Unknown pilot budget") from None
            stopped = {"limit": str(error), "digest": digest}
        after = meter.cost()
        delta = {field: after[field] - before[field] for field in COSTS}
        if stopped:
            stopped.update(delta)
            break
        if isinstance(result, Listing):
            row = {"status": "checked", "paths": len(result.paths)}
        else:
            row = {"status": "failed", "paths": None, "reason": reason(result.reason)}
        rows[digest] = {**row, "hit": hit, **delta}
    return {
        "rows": rows, "cost": meter.cost(), "limits": limits, "stopped": stopped,
        "elapsed_ms": (time.monotonic_ns() - start) // 1_000_000,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


def _count(n):
    return type(n) is int and n >= 0


def _check_limits(limits):
    if (not isinstance(limits, dict) or limits.keys() != LIMITS.keys()
            or not all(_count(limits[k]) and limits[k] <= LIMITS[k] for k in COSTS)
            or type(limits["seconds"]) not in (int, float) or not 0 <= limits["seconds"] <= LIMITS["seconds"]):
        raise ValueError("Invalid pilot budget")


def _check_cost(record, extra):
    if (not isinstance(record, dict) or record.keys() != set(COSTS) | extra
            or not all(_count(record[field]) and record[field] <= LIMITS[field] for field in COSTS)
            or record["body_bytes"] and not record["requests"]
            or record["storage_bytes"] and not record["body_bytes"]):
        raise ValueError("Invalid pilot cost")


def _check_row(row, legacy, previous, cached):
    failed = isinstance(row, dict) and row.get("status") == "failed"
    fields = {"status", "paths", "hit"}
    if failed:
        fields.add("reason")
    _check_cost(row, fields)
    checked = row["status"] == "checked"
    if (row["status"] not in ("checked", "failed", "unsupported")
            or (row["status"] == "unsupported") != legacy
            or not (_count(row["paths"]) if checked else row["paths"] is None)
            or failed and (not isinstance(row["reason"], str) or reason(row["reason"]) != row["reason"])):
        raise ValueError("Invalid pilot outcome")
    if (row["hit"] is not cached
            or cached and (not checked or previous and previous["paths"] != row["paths"])
            or (legacy or cached) and any(row[field] for field in COSTS)
            or bool(row["storage_bytes"]) != (checked and not cached)
            or checked and not cached and not row["body_bytes"]):
        raise ValueError("Inconsistent pilot cache or transfer")


def _validate(run, selected, prior):
    fields = {"rows", "cost", "limits", "stopped", "elapsed_ms", "peak_rss_kib"}
    if (not isinstance(run, dict) or run.keys() != fields
            or not _count(run["elapsed_ms"]) or not _count(run["peak_rss_kib"])
            or not isinstance(run["rows"], dict)):
        raise ValueError("Invalid pilot pass")
    rows, stopped = run["rows"], run["stopped"]
    _check_cost(run["cost"], set())
    limits = run["limits"]
    _check_limits(limits)
    if any(run["cost"][k] > limits[k] for k in COSTS):
        raise ValueError("Pilot exceeded its budget")
    if rows.keys() != set(islice(selected, len(rows))) or (stopped is None) != (len(rows) == len(selected)):
        raise ValueError("Unexpected pilot sample")
    total = Counter(dict.fromkeys(COSTS, 0))
    if stopped is not None:
        _check_cost(stopped, {"limit", "digest"})
        pin = list(selected)[len(rows)]
        if (stopped["digest"] != pin or not isinstance(stopped["limit"], str) or stopped["limit"] not in LIMITS
                or stopped["limit"] == "requests" and run["cost"]["requests"] != limits["requests"]
                or not selected[pin].startswith("conda/")):
            raise ValueError("Invalid pilot interruption")
        total.update({key: stopped[key] for key in COSTS})

    for pin, row in rows.items():
        previous = prior["rows"].get(pin) if prior else None
        cached = previous is not None and previous["status"] == "checked"
        if prior and prior["stopped"] and prior["stopped"]["digest"] == pin:
            cached = bool(prior["stopped"]["storage_bytes"])
        _check_row(row, selected[pin].startswith("tar.bz2/"), previous, cached)
        total.update({key: row[key] for key in COSTS})
    if dict(total) != run["cost"]:
        raise ValueError("Pilot totals do not match the observed reads")


def _summarize(run, selected, groups):
    measured = defaultdict(list)
    statuses = Counter()
    for pin, row in run["rows"].items():
        statuses[row["status"]] += 1
        if row["status"] != "unsupported":
            measured[selected[pin]].append(row)
    observed = {
        **run["cost"], "elapsed_ms": run["elapsed_ms"], "peak_rss_kib": run["peak_rss_kib"],
        "checked": statuses["checked"], "failed": statuses["failed"], "unsupported": statuses["unsupported"],
        "queued": len(selected) - len(run["rows"]), "hits": sum(r["hit"] for r in run["rows"].values()),
    }
    projection = {"represented": 0, "unrepresented": 0}
    totals = {field: Counter() for field in COSTS}
    for label, pins in groups.items():
        if label.startswith("tar.bz2/"):
            continue
        if not measured[label]:
            projection["unrepresented"] += len(pins)
            continue
        projection["represented"] += len(pins)
        for field in COSTS:
            values = [r[field] for r in measured[label]]
            unseen = len(pins) - len(values)
            totals[field]["estimate"] += len(pins) * Fraction(sum(values), len(values))
            totals[field]["low"] += sum(values) + unseen * min(values)
            totals[field]["high"] += sum(values) + unseen * max(values)
    for field in COSTS:
        projection[field] = {k: round(v) for k, v in totals[field].items()} or None
    return {"observed": observed, "projection": projection}


def report(builds, cold, warm):
    cutoff, groups = _strata(builds)
    selected = _draw(groups)
    _validate(cold, selected, None)
    _validate(warm, selected, cold)
    counts = Counter(selected.values())
    return {
        "population": len(builds), "legacy": sum(len(v) for k, v in groups.items() if k.startswith("tar.bz2/")),
        "age_cutoff_ms": cutoff, "sample": selected, "limits": LIMITS.copy(), "concurrency": 1,
        "strata": {k: {"population": len(v), "sampled": counts[k]} for k, v in sorted(groups.items())},
        "cold": _summarize(cold, selected, groups), "warm": _summarize(warm, selected, groups),
    }
