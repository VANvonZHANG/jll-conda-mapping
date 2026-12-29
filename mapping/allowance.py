"""Charge a manifest batch against a locked campaign's cumulative allowance."""

from time import monotonic

from .batches import run_batch
from .meter import Meter


def read_batch(builds, work, limits, spent, save):
    started = monotonic()
    remaining = {key: limit - spent[key] for key, limit in limits.items()}

    def charge(cost, seconds):
        total = {key: spent[key] + amount for key, amount in cost.items()}
        save(dict(total, seconds=seconds))

    def meter_factory(*, reserve, **budget):
        def persist(projected):
            reserve(projected)
            charge(projected, limits["seconds"])

        budget["seconds"] = max(0, budget["seconds"] - (monotonic() - started))
        budget["storage_bytes"] = remaining["storage_bytes"]
        return Meter(**budget, reserve=persist, clock=monotonic)

    save(dict(spent, seconds=limits["seconds"]))
    batch_limits = dict(remaining, storage_bytes=limits["storage_bytes"])
    rows, stats = run_batch(builds, work, batch_limits, meter_factory=meter_factory, pause_on_throttle=True)
    elapsed = monotonic() - started
    charge(stats["cost"], min(limits["seconds"], spent["seconds"] + elapsed))
    return rows, stats
