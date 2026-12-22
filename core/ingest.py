import duckdb
import pandas as pd
from pathlib import Path
from core.cleaner import tier1_clean
from core.file_handler import DATA_DIR


def load_dictionary(path=None) -> str:
    """Load an optional user-provided data dictionary text file."""
    dictionary_path = Path(path) if path is not None else DATA_DIR / "data_dictionary.txt"
    return dictionary_path.read_text(encoding="utf-8").strip() if dictionary_path.exists() else ""


def read_csv_safe(path: str) -> pd.DataFrame:
    """Read a CSV with a latin-1 fallback for encoding errors."""
    try:
        return pd.read_csv(path)
    except UnicodeDecodeError:
        return pd.read_csv(path, encoding="latin-1")


def load_csv(path: str, table: str = "data"):
    """Load a CSV into DuckDB as raw + Tier-1-cleaned tables. Source file is never modified."""
    raw = read_csv_safe(path)
    clean, log = tier1_clean(raw.copy())

    con = duckdb.connect()
    con.register("raw_df", raw)
    con.register("clean_df", clean)
    # Preserve original untouched data and a cleaned analytical copy.
    con.execute(f'CREATE TABLE "{table}_raw" AS SELECT * FROM raw_df')
    con.execute(f'CREATE TABLE "{table}" AS SELECT * FROM clean_df')
    # Unregister temporary DataFrame views so they are not mistaken for tables.
    try:
        con.unregister("raw_df")
        con.unregister("clean_df")
    except Exception:  # noqa: BLE001
        pass
    return con, log


def get_schema(con, table: str = "data", sample_n: int = 3) -> str:
    """Build a compact schema description with types, samples, and date ranges."""
    rows = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    columns = con.execute(f'DESCRIBE "{table}"').fetchall()

    lines = [f'Table: {table} ({rows:,} rows)', "Columns:"]
    for name, dtype, *_ in columns:
        if dtype.startswith(("DATE", "TIMESTAMP")):
            lo, hi = con.execute(
                f'SELECT MIN("{name}"), MAX("{name}") FROM "{table}"'
            ).fetchone()
            lines.append(f"- {name} ({dtype}), range: {lo} to {hi}")
        else:
            samples = con.execute(
                f'SELECT DISTINCT "{name}" FROM "{table}" '
                f'WHERE "{name}" IS NOT NULL LIMIT {sample_n}'
            ).fetchall()
            lines.append(
                f"- {name} ({dtype}), e.g. {', '.join(str(s[0]) for s in samples)}"
            )
    return "\n".join(lines)


def add_table(con, path: str, table: str):
    """Load another CSV as an additional cleaned table. Does not drop existing tables."""
    if not table.replace("_", "").isalnum():
        raise ValueError(f"Unsafe table name: {table}")
    raw = read_csv_safe(path)
    clean, log = tier1_clean(raw.copy())
    view = f"_tmp_{table}"
    con.register(view, clean)
    con.execute(f'DROP TABLE IF EXISTS "{table}"')
    con.execute(f'CREATE TABLE "{table}" AS SELECT * FROM {view}')
    try:
        con.unregister(view)
    except Exception:  # noqa: BLE001
        pass
    return log


def list_tables(con) -> list[str]:
    """Return user tables available in the DuckDB connection."""
    rows = con.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'main' ORDER BY table_name"
    ).fetchall()
    return [r[0] for r in rows]
