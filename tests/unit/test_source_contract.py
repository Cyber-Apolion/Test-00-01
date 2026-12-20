"""Bronze reading: encoding tolerance, the column contract and raw text preservation."""

import pytest

from apolion.bronze import SchemaError, read_source, read_sources
from apolion.config import SOURCE_SCHEMA


def test_utf8_bom_from_windows_tools_is_tolerated(tmp_path):
    header = ",".join(SOURCE_SCHEMA["products"])
    (tmp_path / "products.csv").write_bytes(("\ufeff" + header + "\r\n1,P,Software,10.00\r\n").encode("utf-8"))
    frame = read_source(tmp_path, "products")
    assert list(frame.columns) == list(SOURCE_SCHEMA["products"])
    assert frame.iloc[0]["product_id"] == "1"


def test_extra_columns_are_allowed_and_preserved(tmp_path):
    header = ",".join(SOURCE_SCHEMA["products"]) + ",extra_note"
    (tmp_path / "products.csv").write_text(header + "\n1,P,Software,10.00,hello\n", encoding="utf-8")
    assert "extra_note" in read_source(tmp_path, "products").columns


def test_missing_required_column_raises_schema_error_naming_it(tmp_path):
    (tmp_path / "products.csv").write_text("product_id,product_name\n1,P\n", encoding="utf-8")
    with pytest.raises(SchemaError) as exc:
        read_source(tmp_path, "products")
    assert "category" in str(exc.value) and "list_price" in str(exc.value)


def test_values_are_read_as_text_so_bronze_is_raw(tmp_path):
    header = ",".join(SOURCE_SCHEMA["products"])
    (tmp_path / "products.csv").write_text(header + "\n007,P,Software,\n", encoding="utf-8")
    frame = read_source(tmp_path, "products")
    assert frame.iloc[0]["product_id"] == "007"  # leading zero preserved
    assert frame.iloc[0]["list_price"] == ""  # empty stays empty, not NaN


def test_read_sources_requires_every_entity(tmp_path):
    (tmp_path / "customers.csv").write_text(",".join(SOURCE_SCHEMA["customers"]) + "\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        read_sources(tmp_path)
