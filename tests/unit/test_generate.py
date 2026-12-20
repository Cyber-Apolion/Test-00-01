import hashlib

import pytest

from apolion.generate import generate_sources


def _digest(directory) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(directory.glob("*.csv"))}


def test_generation_is_deterministic(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    generate_sources(a, n_customers=30, n_products=8, n_orders=200, seed=1, defect_rate=0.1)
    generate_sources(b, n_customers=30, n_products=8, n_orders=200, seed=1, defect_rate=0.1)
    assert _digest(a) == _digest(b)


def test_different_seed_changes_output(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    generate_sources(a, n_customers=30, n_products=8, n_orders=200, seed=1)
    generate_sources(b, n_customers=30, n_products=8, n_orders=200, seed=2)
    assert _digest(a) != _digest(b)


def test_manifest_row_counts_match_files(tmp_path):
    manifest = generate_sources(tmp_path, n_customers=20, n_products=5, n_orders=100, seed=3, defect_rate=0.2)
    lines = {name: sum(1 for _ in (tmp_path / f"{name}.csv").open(encoding="utf-8")) - 1
             for name in ("customers", "products", "orders")}
    assert lines == manifest["row_counts"]


def test_zero_defect_rate_injects_nothing(tmp_path):
    manifest = generate_sources(tmp_path, n_customers=20, n_products=5, n_orders=100, seed=3, defect_rate=0.0)
    assert all(counts == {} for counts in manifest["injected"].values())


@pytest.mark.parametrize("rate", [-0.1, 1.0])
def test_invalid_defect_rate(tmp_path, rate):
    with pytest.raises(ValueError):
        generate_sources(tmp_path, defect_rate=rate)
