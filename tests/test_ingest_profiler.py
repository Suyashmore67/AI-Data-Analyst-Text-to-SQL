from pathlib import Path

import pandas as pd

from core.dictionary import generate_data_dictionary
from core.ingest import get_schema, load_csv, list_tables
from core.profiler import profile


def test_load_csv_schema_and_profile(tmp_path: Path):
    csv_path = tmp_path / "sample.csv"
    pd.DataFrame(
        {
            "Order ID": [1, 2, 2],
            "Country": ["UK", "uk", "FR"],
            "Amount": [10.5, 20.0, -5.0],
            "Order Date": ["2021-01-01", "2021-02-01", "2021-03-01"],
        }
    ).to_csv(csv_path, index=False)

    con, log = load_csv(str(csv_path), table="data")
    tables = set(list_tables(con))
    assert "data" in tables
    assert "data_raw" in tables
    assert "raw_df" not in tables

    schema = get_schema(con)
    assert "order_id" in schema.lower() or "Order" in schema or "order_id" in schema
    assert "Columns:" in schema

    report = profile(con)
    assert any("DATA QUALITY REPORT" in line for line in report)

    dictionary = generate_data_dictionary(con)
    assert "DATA DICTIONARY" in dictionary
    assert "amount" in dictionary
    assert log  # at least column rename / date conversion
