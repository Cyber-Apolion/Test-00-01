"""Publication protocol: build lock, atomic publish, quarantine."""

import pytest

from apolion.config import CANDIDATE_FILENAME, LOCK_FILENAME, QUARANTINE_DIRNAME
from apolion.publish import BuildInProgress, build_lock, candidate_path, publish, quarantine


def test_lock_is_created_and_removed(tmp_path):
    lock = tmp_path / LOCK_FILENAME
    with build_lock(tmp_path):
        assert lock.exists()
    assert not lock.exists()


def test_second_lock_is_refused_without_touching_the_first(tmp_path):
    lock = tmp_path / LOCK_FILENAME
    with build_lock(tmp_path):
        with pytest.raises(BuildInProgress, match="stale"):
            with build_lock(tmp_path):
                pass
        assert lock.exists(), "a refused run must not delete the holder's lock"
    assert not lock.exists()


def test_lock_is_released_even_when_the_build_fails(tmp_path):
    with pytest.raises(RuntimeError):
        with build_lock(tmp_path):
            raise RuntimeError("boom")
    assert not (tmp_path / LOCK_FILENAME).exists()


def test_publish_replaces_the_published_file_in_one_step(tmp_path):
    published = tmp_path / "apolion.sqlite"
    published.write_bytes(b"old")
    candidate = candidate_path(tmp_path)
    candidate.write_bytes(b"new")
    publish(candidate, published)
    assert published.read_bytes() == b"new"
    assert not candidate.exists()


def test_quarantine_moves_the_candidate_aside(tmp_path):
    candidate = candidate_path(tmp_path)
    candidate.write_bytes(b"bad build")
    target = quarantine(candidate, "batch_x")
    assert target.parent.name == QUARANTINE_DIRNAME
    assert target.read_bytes() == b"bad build"
    assert not candidate.exists()
    assert candidate.name == CANDIDATE_FILENAME
