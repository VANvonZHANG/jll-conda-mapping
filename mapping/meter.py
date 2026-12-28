"""Bound one serial pass over Conda path declarations, including failed attempts."""

import time
from functools import partial
from pathlib import Path
from threading import TIMEOUT_MAX, Lock

from .metadata import inspect_build
from .metadata_cache import Reading, lookup


class BudgetStop(RuntimeError):
    """The current build remains queued until the caller grants more budget."""


class Meter:
    def __init__(self, *, requests: int, body_bytes: int, seconds: float, storage_bytes: int,
                 opener=None, clock=time.monotonic, reserve=None):
        self._limits = dict(requests=requests, body_bytes=body_bytes, storage_bytes=storage_bytes)
        if any(type(value) is not int or value < 0 for value in self._limits.values()):
            raise ValueError("Expected nonnegative integer budgets")
        if type(seconds) not in (int, float) or not 0 <= seconds <= TIMEOUT_MAX:
            raise ValueError("Invalid time budget")
        self._seconds = seconds
        self._clock = clock
        self._deadline = clock() + seconds
        self._reserve = reserve
        self._cost = dict.fromkeys(self._limits, 0)
        self._opener = opener
        self._lock = Lock()

    def limits(self):
        return dict(self._limits, seconds=self._seconds)

    def cost(self):
        return self._cost.copy()

    def remaining(self):
        seconds = self._deadline - self._clock()
        if seconds <= 0:
            raise BudgetStop("seconds")
        return seconds

    def _grant(self, **charges):
        self.remaining()
        projected = self.cost()
        for key, amount in charges.items():
            projected[key] += amount
            if projected[key] > self._limits[key]:
                raise BudgetStop(key)
        if self._reserve is not None:
            try:
                self._reserve(projected)
            except (OSError, ValueError) as error:
                # The archive reader would classify a checkpoint error as a failed download.
                raise RuntimeError("Cannot persist the budget reservation") from error
        return self.remaining()

    def before_request(self, maximum):
        timeout = self._grant(requests=1, body_bytes=maximum)
        self._cost["requests"] += 1
        return min(30, timeout)

    def received(self, size):
        self._cost["body_bytes"] += size
        self.remaining()

    def before_write(self, size):
        self._grant(storage_bytes=size)

    def stored(self, size):
        self._cost["storage_bytes"] += size

    def read(self, build, cache: Path | None = None) -> Reading:
        if not self._lock.acquire(timeout=self.remaining()):
            raise BudgetStop("seconds")
        try:
            inspect = partial(inspect_build, opener=self._opener, meter=self)
            reading = lookup(build, cache, inspect=inspect, meter=self)
            self.remaining()
            return reading
        finally:
            self._lock.release()
