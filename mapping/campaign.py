"""Resume one manifest page against an explicit cumulative allowance."""

import argparse
import fcntl
import json
from pathlib import Path

from . import manifest_batch, metadata_cache
from .allowance import read_batch
from .evidence import digest
from .local_state import locked, replace_json
from .pilot import LIMITS
from .priority import PriorityPage
from .provider_cli import combined
from .publish import encode
from .refresh import stage
from .select_builds import load_selection


DEFAULT_BATCHES = (manifest_batch.ROOT, Path("priority"), Path("campaign/priority-1"), Path("campaign/priority-2"))


def queue(selection, builds, rows):
    pending = [sha for sha, pin in builds.items() if sha not in rows and pin["url"].endswith(".conda")]
    counts = selection["counts"]
    return {
        "listed": sum("paths" in row for row in rows.values()),
        "failed": sum("reason" in row and builds[sha]["url"].endswith(".conda") for sha, row in rows.items()),
        "legacy": sum(pin["url"].endswith(".tar.bz2") for pin in builds.values()),
        "excluded": counts["skipped"],
        "excluded_locks": {k: v for k, v in counts["locks"].items() if k != "exact"},
        "pending": len(pending),
        "pending_recent": sum(builds[sha]["recent"] for sha in pending),
        "pending_locked": sum(builds[sha]["locked"] for sha in pending),
        "next_page": sorted(builds).index(min(pending)) // 32 if pending else None,
    }


def _load(path, key):
    if path.is_symlink():
        raise ValueError("Unexpected ledger link")
    if not path.exists():
        if any(path.parent.iterdir()):
            raise ValueError("Missing campaign ledger")
        return dict(key=key, grant=0, spent=dict.fromkeys(LIMITS, 0), active=None, completed={})
    raw = path.read_bytes()
    state = json.loads(raw)["state"]
    if state["key"] != key or encode({"state": state, "checksum": digest(state)}) != raw:
        raise ValueError("Damaged ledger or changed campaign inputs")
    return state


def advance(selection, builds, seeds, work, output, page, grant, *, requests=None):
    manifest_batch.separate_work(work, output, *seeds)
    if output.is_symlink():
        raise ValueError("Choose a separate campaign destination")
    _, known = combined(seeds, selection, builds)
    key = dict(selection=digest(selection), reader=metadata_cache.READER_VERSION, seeds=digest(known), limits=LIMITS)
    name = f"priority-{page.number}" if isinstance(page, PriorityPage) else f"page-{page}"
    chosen = manifest_batch.choose(builds, page)
    ledger = work / "ledger.json"
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    with locked(work, fcntl.LOCK_EX) as fd:
        state = _load(ledger, key)

        def save(spent):
            state["spent"] = spent
            replace_json(ledger, {"state": state, "checksum": digest(state)}, fd)

        for slug, checksum in state["completed"].items():
            _, prior = manifest_batch.replay(output / slug, selection, builds)
            if digest(prior) != checksum:
                raise ValueError("Completed campaign page changed")
            known.update(prior)

        def result(stats=None):
            status = queue(selection, builds, known)
            if state["active"]:
                status.update(next_page=None, resume_page=state["active"]["page"])
            return {"page": name, "grant": state["grant"], "spent": state["spent"],
                    "batch": stats, "queue": status}

        if name in state["completed"]:
            return result()
        if not 1 <= grant <= state["grant"] + 1 or grant < state["grant"]:
            raise ValueError("Repeat the current grant or increase it by one")
        limits = {k: v * grant for k, v in LIMITS.items()}
        if requests is not None:
            if not state["spent"]["requests"] <= requests <= limits["requests"]:
                raise ValueError("Invalid cumulative request limit")
            limits["requests"] = requests
        pending = {sha: pin for sha, pin in chosen.items() if sha not in known}
        active = dict(page=name, pins=digest(pending))
        if state["active"] not in (None, active):
            raise ValueError("Resume the unfinished campaign page first")
        target = output / name
        if state["active"] is None and target.exists():
            raise FileExistsError("Unexpected campaign page")
        state.update(grant=grant, active=active)
        save(state["spent"])
        rows, stats = read_batch(pending, work / "pins", limits, state["spent"], save)
        if stats["queued"]:
            return result(stats)
        rows.update({sha: known[sha] for sha in chosen.keys() & known.keys()})
        files = manifest_batch.snapshot(selection, chosen, page, rows)
        output.mkdir(parents=True, exist_ok=True)
        stage(target, files)
        manifest_batch.replay(target, selection, builds)
        known.update(rows)
        state["completed"][name] = digest(rows)
        state["active"] = None
        save(state["spent"])
        return result(stats)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", action="append", type=Path, help="Completed seed batch, repeatable")
    parser.add_argument("--work", type=Path)
    parser.add_argument("--collect", type=Path)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--priority", type=int)
    scope.add_argument("--page", type=int)
    parser.add_argument("--grant", type=int, help="Cumulative pilot budgets, starting at 1")
    parser.add_argument("--requests", type=int, help="Lower the cumulative request ceiling for this run")
    args = parser.parse_args()
    collect = (args.work, args.collect, args.grant, args.page if args.priority is None else args.priority)
    if any(x is not None for x in (*collect, args.requests)) and None in collect:
        parser.error("Collection requires --work, --collect, --grant and either --page or --priority")
    selection, builds = load_selection()
    seeds = args.batch or DEFAULT_BATCHES
    if not args.collect:
        print(json.dumps(queue(selection, builds, combined(seeds, selection, builds)[1])))
        return
    page = args.page if args.priority is None else manifest_batch.priority_page(selection, builds, args.priority)
    result = advance(selection, builds, seeds, args.work, args.collect, page, args.grant, requests=args.requests)
    print(json.dumps(result))
    if result["batch"] and result["batch"]["queued"]:
        raise SystemExit("Unfinished page. Resume with the same inputs.")


if __name__ == "__main__":
    main()
