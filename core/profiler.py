"""Generic data-quality profiler. It REPORTS problems and never changes data."""
from core.cleaner import ID_TOKENS

NUMERIC = {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "FLOAT", "DOUBLE", "DECIMAL"}


def _is_id(col: str) -> bool:
    return bool(set(col.split("_")) & ID_TOKENS)


def numeric_stats(con, table, col):
    q = f'"{col}"'
    q1, q3, lo, hi = con.execute(
        f"SELECT quantile_cont({q}, 0.25), quantile_cont({q}, 0.75), MIN({q}), MAX({q}) FROM {table}"
    ).fetchone()
    if q1 is None:
        return None
    negatives, zeros = con.execute(
        f"SELECT COUNT(*) FILTER (WHERE {q} < 0), COUNT(*) FILTER (WHERE {q} = 0) FROM {table}"
    ).fetchone()
    outliers = None
    iqr = q3 - q1
    if iqr > 0:
        low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        outliers = con.execute(
            f"SELECT COUNT(*) FROM {table} WHERE {q} < {low} OR {q} > {high}"
        ).fetchone()[0]
    return {"min": lo, "max": hi, "negatives": negatives, "zeros": zeros, "outliers": outliers}


def inconsistent_categories(con, table, col):
    q = f'"{col}"'
    return con.execute(f"""
        SELECT COUNT(*) FROM (
            SELECT LOWER(TRIM({q})) AS k FROM {table}
            WHERE {q} IS NOT NULL
            GROUP BY k HAVING COUNT(DISTINCT {q}) > 1)
    """).fetchone()[0]


def minority_patterns(con, table, col, max_share=0.05, max_len=20):
    q = f'"{col}"'
    longest = con.execute(f"SELECT MAX(LENGTH({q})) FROM {table}").fetchone()[0]
    if longest is None or longest > max_len:
        return []
    rows = con.execute(f"""
        SELECT regexp_replace(regexp_replace({q}, '[0-9]', '9', 'g'), '[A-Za-z]', 'A', 'g') AS shape,
               COUNT(*) AS n, MIN({q}) AS example
        FROM {table} WHERE {q} IS NOT NULL
        GROUP BY shape ORDER BY n DESC
    """).fetchall()
    total = sum(r[1] for r in rows)
    if not rows or "9" not in rows[0][0]:
        return []
    return [r for r in rows if r[1] / total < max_share][:5]


def profile(con, table="data"):
    total = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    distinct_rows = con.execute(f'SELECT COUNT(*) FROM (SELECT DISTINCT * FROM "{table}")').fetchone()[0]
    lines = [f"DATA QUALITY REPORT ({total:,} rows)",
             f"- Exact duplicate rows: {total - distinct_rows:,}"]

    for name, dtype, *_ in con.execute(f"DESCRIBE {table}").fetchall():
        q = f'"{name}"'
        nulls = con.execute(f"SELECT COUNT(*) - COUNT({q}) FROM {table}").fetchone()[0]
        if nulls:
            lines.append(f"- {name}: {100 * nulls / total:.1f}% missing ({nulls:,} rows)")

        base = dtype.split("(")[0]
        if base in NUMERIC and not _is_id(name):
            s = numeric_stats(con, table, name)
            if s:
                if s["negatives"]:
                    lines.append(f"- {name}: {s['negatives']:,} negative values (min {s['min']})")
                if s["zeros"]:
                    lines.append(f"- {name}: {s['zeros']:,} zero values")
                if s["outliers"]:
                    lines.append(f"- {name}: {s['outliers']:,} statistical outliers "
                                 f"(IQR rule, max {s['max']}); unusual, not necessarily wrong")
        elif base == "VARCHAR":
            variants = inconsistent_categories(con, table, name)
            if variants:
                lines.append(f"- {name}: {variants:,} values written in inconsistent case/spacing")
            for shape, n, example in minority_patterns(con, table, name):
                lines.append(f"- {name}: {n:,} rows with unusual format '{shape}' (e.g. {example})")

    return lines           