"""Collect declarations without interpreting missing evidence as a missing file."""

import re
from concurrent.futures import ThreadPoolExecutor

from .metadata import Listing
from .metadata_cache import lookup
from .project_locks import locked_build


def observations(builds, cache=None, *, reader=lookup):
    def inspect(item):
        digest, build = item
        pin = locked_build(build["url"], build)
        if digest != pin["sha256"] or not pin.items() <= build.items():
            raise ValueError("Inconsistent archive identity")
        reading, hit = reader(pin, cache)
        transfer = {"requests": reading.requests, "body_bytes": reading.body_bytes, "cache_hit": hit}
        if isinstance(reading, Listing):
            return digest, {"paths": reading.paths}, transfer
        return digest, {"reason": reason(reading.reason)}, transfer

    listings, costs = {}, {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for digest, result, transfer in pool.map(inspect, sorted(builds.items())):
            listings[digest] = result
            costs[digest] = transfer
    return listings, costs


def reason(message):
    if message == "Unsupported archive format" or re.fullmatch(r"HTTP [0-9]{3}", message):
        return message
    if message in ("Expected exact HTTP range response", "Range unavailable"):
        return "Range unavailable"
    if message == "Zstandard window exceeds limit" or "Frame requires too much memory for decoding" in message:
        return "Zstandard window exceeds limit"
    return "Metadata unavailable"
