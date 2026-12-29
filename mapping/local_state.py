"""Serialize access to private JSON checkpoints on Linux."""

import fcntl
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .publish import encode


@contextmanager
def locked(directory, mode):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, mode)
        yield fd
    finally:
        os.close(fd)


def replace_json(path, value, directory_fd):
    with tempfile.TemporaryDirectory(dir=path.parent) as scratch:
        temporary = Path(scratch) / path.name
        with temporary.open("wb") as stream:
            stream.write(encode(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        os.fsync(directory_fd)
