from core.sql_validator import validate_sql


def test_allows_select_and_applies_limit():
    result = validate_sql("SELECT invoice, price FROM data", allowed_tables={"data"}, max_rows=10)
    assert result.ok
    assert "LIMIT" in result.sql.upper()
    assert result.limited is True


def test_rejects_drop():
    result = validate_sql("DROP TABLE data", allowed_tables={"data"})
    assert not result.ok


def test_rejects_multiple_statements():
    result = validate_sql("SELECT 1; SELECT 2", allowed_tables={"data"})
    assert not result.ok
    assert any("Multiple" in e for e in result.errors)


def test_rejects_unknown_table():
    result = validate_sql("SELECT * FROM secrets", allowed_tables={"data"})
    assert not result.ok
    assert any("Unauthorized" in e for e in result.errors)


def test_allows_cte_with_known_table():
    sql = """
    WITH x AS (SELECT country, SUM(price) AS s FROM data GROUP BY country)
    SELECT * FROM x ORDER BY s DESC
    """
    result = validate_sql(sql, allowed_tables={"data"}, max_rows=50)
    assert result.ok
