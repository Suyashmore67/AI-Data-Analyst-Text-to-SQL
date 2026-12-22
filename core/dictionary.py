"""Generate and format a data dictionary from DuckDB schema + profiling."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from core.cleaner import ID_TOKENS
from core.file_handler import DATA_DIR
from core.ingest import load_dictionary


NUMERIC = {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "FLOAT", "DOUBLE", "DECIMAL"}


def _is_id(col: str) -> bool:
    return bool(set(col.split("_")) & ID_TOKENS)


def build_column_profiles(con, table: str = "data", sample_n: int = 5) -> list[dict[str, Any]]:
    """Collect per-column profiling facts used by the dictionary and LLM context."""
    total = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] or 0
    columns = con.execute(f'DESCRIBE "{table}"').fetchall()
    profiles: list[dict[str, Any]] = []

    for name, dtype, *_ in columns:
        q = f'"{name}"'
        nulls = con.execute(f'SELECT COUNT(*) - COUNT({q}) FROM "{table}"').fetchone()[0]
        uniques = con.execute(f'SELECT COUNT(DISTINCT {q}) FROM "{table}"').fetchone()[0]
        samples = con.execute(
            f'SELECT DISTINCT {q} FROM "{table}" WHERE {q} IS NOT NULL LIMIT {sample_n}'
        ).fetchall()
        entry: dict[str, Any] = {
            "name": name,
            "dtype": dtype,
            "missing_count": int(nulls),
            "missing_pct": round(100.0 * nulls / total, 2) if total else 0.0,
            "unique_count": int(uniques),
            "sample_values": [s[0] for s in samples],
            "is_identifier": _is_id(name),
            "issues": [],
            "stats": {},
        }

        base = dtype.split("(")[0]
        if base in NUMERIC and not _is_id(name):
            stats = con.execute(
                f'SELECT MIN({q}), MAX({q}), AVG({q}), '
                f'quantile_cont({q}, 0.25), quantile_cont({q}, 0.5), quantile_cont({q}, 0.75) '
                f'FROM "{table}"'
            ).fetchone()
            entry["stats"] = {
                "min": stats[0],
                "max": stats[1],
                "mean": stats[2],
                "p25": stats[3],
                "p50": stats[4],
                "p75": stats[5],
            }
            if stats[0] is not None and stats[0] < 0:
                entry["issues"].append("contains negative values")
        elif base.startswith(("DATE", "TIMESTAMP")):
            lo, hi = con.execute(f'SELECT MIN({q}), MAX({q}) FROM "{table}"').fetchone()
            entry["stats"] = {"min": str(lo) if lo is not None else None,
                              "max": str(hi) if hi is not None else None}
        elif base == "VARCHAR":
            inconsistent = con.execute(f"""
                SELECT COUNT(*) FROM (
                    SELECT LOWER(TRIM({q})) AS k FROM "{table}"
                    WHERE {q} IS NOT NULL
                    GROUP BY k HAVING COUNT(DISTINCT {q}) > 1)
            """).fetchone()[0]
            if inconsistent:
                entry["issues"].append(f"{inconsistent} case/spacing variants")

        if nulls and total and (nulls / total) >= 0.2:
            entry["issues"].append("high missingness (>=20%)")

        profiles.append(entry)
    return profiles


def generate_data_dictionary(
    con,
    table: str = "data",
    user_dictionary: str | None = None,
) -> str:
    """
    Build a readable data dictionary.
    User-provided dictionary text (if any) is preserved at the top.
    Auto-generated column facts follow and never invent business meanings.
    """
    user_text = (user_dictionary if user_dictionary is not None else load_dictionary()).strip()
    total = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    profiles = build_column_profiles(con, table)

    lines = [
        f"DATA DICTIONARY for table `{table}` ({total:,} rows)",
        "",
    ]
    if user_text:
        lines.extend(["User-provided descriptions:", user_text, ""])

    lines.append("Auto-generated column reference (facts only; no invented business meaning):")
    for p in profiles:
        samples = ", ".join(repr(v) for v in p["sample_values"][:5]) or "n/a"
        lines.append(
            f"- {p['name']} ({p['dtype']}): "
            f"missing={p['missing_pct']}%, unique={p['unique_count']}, "
            f"samples=[{samples}]"
        )
        if p["stats"]:
            stats_bits = ", ".join(f"{k}={v}" for k, v in p["stats"].items() if v is not None)
            if stats_bits:
                lines.append(f"  stats: {stats_bits}")
        if p["is_identifier"]:
            lines.append("  note: treated as identifier; avoid numeric aggregations unless asked")
        for issue in p["issues"]:
            lines.append(f"  quality: {issue}")

    return "\n".join(lines)


def save_data_dictionary(text: str, path: Path | None = None) -> Path:
    """Persist dictionary text under data/ (does not overwrite user source CSV)."""
    out = path or (DATA_DIR / "generated_data_dictionary.txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return out


def get_effective_dictionary(con, table: str = "data") -> str:
    """Combine optional user dictionary with auto-generated column facts."""
    return generate_data_dictionary(con, table=table)
