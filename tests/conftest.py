import pytest

from apolion.generate import generate_sources


@pytest.fixture(scope="session")
def small_sources(tmp_path_factory):
    """A small, deterministic source extract with injected defects."""
    out = tmp_path_factory.mktemp("raw")
    manifest = generate_sources(out, n_customers=60, n_products=12, n_orders=600, seed=7, defect_rate=0.05)
    return out, manifest
