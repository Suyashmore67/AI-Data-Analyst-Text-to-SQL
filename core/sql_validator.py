"""Programmatic SQL safety validation using SQLGlot."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError


ALLOWED_ROOT_TYPES = tuple(
    t for t in (exp.Select, exp.Union, getattr(exp, "Except", None), getattr(exp, "Intersect", None))
    if t is not None
)

_FORBIDDEN_NAMES = (
    "Insert", "Update", "Delete", "Drop", "Create", "Alter", "Command", "Copy",
    "TruncateTable", "Grant", "Set", "Use", "Attach", "Detach", "Pragma",
    "Transaction", "Commit", "Rollback",
)
FORBIDDEN_TYPES = tuple(getattr(exp, name) for name in _FORBIDDEN_NAMES if hasattr(exp, name))

FORBIDDEN_KEYWORDS = {
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "TRUNCATE",
    "COPY", "ATTACH", "DETACH", "PRAGMA", "GRANT", "REVOKE", "CALL",
    "INSTALL", "LOAD", "EXPORT", "IMPORT", "VACUUM", "CHECKPOINT",
}


@dataclass
class ValidationResult:
    ok: bool
    sql: str = ""
    errors: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    limited: bool = False


def _strip_comments_and_fences(sql: str) -> str:
    sql = re.sub(r"```(?:sql)?", "", sql, flags=re.IGNORECASE)
    sql = sql.strip().rstrip(";")
    return sql


def _has_multiple_statements(sql: str) -> bool:
    # After trimming a single trailing semicolon, another ';' means multiple statements.
    return ";" in sql


def _collect_tables(expression: exp.Expression) -> list[str]:
    tables: list[str] = []
    for table in expression.find_all(exp.Table):
        name = table.name
        if name:
            tables.append(name)
    return sorted(set(tables))


def _apply_limit(expression: exp.Expression, max_rows: int) -> tuple[exp.Expression, bool]:
    if not isinstance(expression, exp.Select):
        return expression, False
    existing = expression.args.get("limit")
    if existing is not None:
        try:
            current = int(existing.expression.this)
            if current <= max_rows:
                return expression, False
        except Exception:  # noqa: BLE001
            pass
    limited = expression.limit(max_rows)
    return limited, True


def validate_sql(
    sql: str,
    allowed_tables: set[str] | None = None,
    max_rows: int | None = None,
    dialect: str = "duckdb",
) -> ValidationResult:
    """
    Validate that SQL is a single read-only query referencing allowed tables.
    Returns rewritten SQL with a safety LIMIT when needed.
    """
    max_rows = max_rows if max_rows is not None else int(os.getenv("SQL_MAX_ROWS", "500"))
    cleaned = _strip_comments_and_fences(sql)
    if not cleaned:
        return ValidationResult(ok=False, errors=["Empty SQL"])

    if _has_multiple_statements(cleaned):
        return ValidationResult(ok=False, errors=["Multiple SQL statements are not allowed"])

    upper = cleaned.upper()
    for keyword in FORBIDDEN_KEYWORDS:
        if re.search(rf"\b{keyword}\b", upper):
            return ValidationResult(
                ok=False,
                errors=[f"Forbidden keyword detected: {keyword}"],
            )

    try:
        expressions = sqlglot.parse(cleaned, read=dialect)
    except ParseError as exc:
        return ValidationResult(ok=False, errors=[f"SQL parse error: {exc}"])

    if not expressions or expressions[0] is None:
        return ValidationResult(ok=False, errors=["Could not parse SQL"])
    if len(expressions) != 1:
        return ValidationResult(ok=False, errors=["Multiple SQL statements are not allowed"])

    expression = expressions[0]
    if isinstance(expression, FORBIDDEN_TYPES):
        return ValidationResult(
            ok=False,
            errors=[f"Forbidden statement type: {type(expression).__name__}"],
        )
    if not isinstance(expression, ALLOWED_ROOT_TYPES):
        return ValidationResult(
            ok=False,
            errors=[f"Only read-only SELECT/CTE/UNION queries are allowed; got {type(expression).__name__}"],
        )

    # Reject nested mutating expressions if any slipped through.
    for node in expression.walk():
        if isinstance(node, FORBIDDEN_TYPES):
            return ValidationResult(
                ok=False,
                errors=[f"Forbidden nested operation: {type(node).__name__}"],
            )

    tables = _collect_tables(expression)
    if allowed_tables is not None:
        # Allow CTE names that are not physical tables.
        cte_names = {c.alias_or_name for c in expression.find_all(exp.CTE)}
        unknown = [t for t in tables if t not in allowed_tables and t not in cte_names]
        if unknown:
            return ValidationResult(
                ok=False,
                errors=[f"Unauthorized table reference(s): {', '.join(unknown)}"],
                tables=tables,
            )

    limited = False
    if isinstance(expression, exp.Select):
        expression, limited = _apply_limit(expression, max_rows)
    elif isinstance(expression, (exp.Union, exp.Except, exp.Intersect)):
        # Wrap set operations to enforce a hard row cap.
        # DuckDB requires a subquery alias in FROM clauses.
        expression = exp.Select().select("*").from_(expression.subquery("_set_op")).limit(max_rows)
        limited = True
        tables = _collect_tables(expression)

    rewritten = expression.sql(dialect=dialect)
    return ValidationResult(ok=True, sql=rewritten, tables=tables, limited=limited)
