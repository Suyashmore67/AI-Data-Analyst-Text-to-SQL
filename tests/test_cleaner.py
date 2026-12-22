import pandas as pd

from core.cleaner import tier1_clean


def test_tier1_null_markers_and_column_names():
    df = pd.DataFrame(
        {
            "Customer ID": ["100", "N/A", "101"],
            "Order Date": ["2020-01-01", "2020-02-01", "2020-03-01"],
            "Amount": ["1,000", "2,500", "3"],
        }
    )
    clean, log = tier1_clean(df.copy())
    assert list(clean.columns) == ["customer_id", "order_date", "amount"]
    assert clean["customer_id"].isna().sum() == 1
    assert pd.api.types.is_datetime64_any_dtype(clean["order_date"])
    assert pd.api.types.is_numeric_dtype(clean["amount"])
    assert any("null markers" in x for x in log)
    assert any("date" in x for x in log)


def test_tier1_does_not_remove_duplicates_by_default():
    df = pd.DataFrame({"id": [1, 1], "value": [10, 10]})
    clean, log = tier1_clean(df.copy())
    assert len(clean) == 2
    assert any("duplicate" in x for x in log)
