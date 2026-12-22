from pathlib import Path

import pandas as pd

from core.cleaning_suggestions import apply_suggestion, suggest_cleaning
from core.ingest import load_csv
from core.models import CleaningSuggestion
from core.sql_executor import execute_sql_safely


def test_execute_sql_safely_accepts_select(tmp_path: Path):
    csv_path = tmp_path / "t.csv"
    pd.DataFrame({"country": ["US", "UK"], "price": [1.0, 2.0]}).to_csv(csv_path, index=False)
    con, _ = load_csv(str(csv_path))
    result = execute_sql_safely(
        con,
        "SELECT country, SUM(price) AS total FROM data GROUP BY country ORDER BY total DESC",
        allow_repair=False,
    )
    assert result.ok, result.errors
    assert result.df is not None
    assert len(result.df) == 2


def test_execute_sql_safely_blocks_delete(tmp_path: Path):
    csv_path = tmp_path / "t.csv"
    pd.DataFrame({"a": [1]}).to_csv(csv_path, index=False)
    con, _ = load_csv(str(csv_path))
    result = execute_sql_safely(con, "DELETE FROM data", allow_repair=False)
    assert not result.ok


def test_tier3_suggestion_requires_approval_path():
    df = pd.DataFrame({"x": [1, 1], "y": [1, 1]})
    suggestions = suggest_cleaning(df)
    assert any("duplicate" in s.action for s in suggestions)
    suggestion = next(s for s in suggestions if "duplicate" in s.action)
    cleaned, audit = apply_suggestion(df, suggestion, approved_by="tester")
    assert len(cleaned) == 1
    assert audit and audit[0].approved_by == "tester"
