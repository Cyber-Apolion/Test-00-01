"""Atomic publication of a warehouse build (ADR-014).

A run writes its result to a candidate file. Only when every critical check
passes is the candidate moved over the published warehouse, in one replace
operation. A failed candidate is moved to ``quarantine/`` for diagnosis, and the
last good warehouse stays untouched.

A lock file serialises runs: two runs cannot write the same candidate at once.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from apolion.config import CANDIDATE_FILENAME, LOCK_FILENAME, QUARANTINE_DIRNAME


class BuildInProgress(RuntimeError):
    """Another run holds the warehouse lock."""


@contextmanager
def build_lock(warehouse_dir: Path) -> Iterator[None]:
    """Hold an exclusive lock for the duration of a build.

    Raises ``BuildInProgress`` without touching any other file if the lock exists.
    A lock left behind by a crashed process must be removed by hand; the message
    says so.
    """
    lock = warehouse_dir / LOCK_FILENAME
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise BuildInProgress(
            f"another build holds {lock}. If no run is active, the lock is stale: delete it and retry."
        ) from exc
    try:
        os.write(fd, str(os.getpid()).encode("ascii"))
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)


def candidate_path(warehouse_dir: Path) -> Path:
    return warehouse_dir / CANDIDATE_FILENAME


def publish(candidate: Path, published: Path) -> None:
    """Atomically replace the published warehouse with the candidate.

    The candidate's connection must be closed first, because Windows refuses to
    replace an open file.
    """
    os.replace(candidate, published)


def quarantine(candidate: Path, batch_id: str) -> Path:
    """Move a failed candidate aside so it can be inspected. Returns its new path."""
    qdir = candidate.parent / QUARANTINE_DIRNAME
    qdir.mkdir(parents=True, exist_ok=True)
    target = qdir / f"apolion.{batch_id}.sqlite"
    os.replace(candidate, target)
    return target
