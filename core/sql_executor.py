"""Validate + execute SQL with bounded LLM repair retries."""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

from core.llm import ask_llm, LLMError
from core.sql_gen import extract_sql, is_unanswerable, build_prompt
from core.sql_validator import validate_sql, ValidationResult


@dataclass
class SQLExecutionResult:
    ok: bool
    sql: str = ""
    df: Optional[pd.DataFrame] = None
    errors: list[str] = field(default_factory=list)
    retries: int = 0
    validation: Optional[ValidationResult] = None
    elapsed_ms: float = 0.0


def _repair_prompt(question: str, schema: str, dictionary: str, bad_sql: str, error: str) -> str:
    return f"""You previously generated SQL that failed validation or execution.
Fix it. Return ONLY corrected DuckDB SQL (or SELECT 'CANNOT_ANSWER' AS status).

QUESTION:
{question}

SCHEMA:
{schema}

DATA DICTIONARY:
{dictionary or 'None provided.'}

PREVIOUS SQL:
{bad_sql}

ERROR:
{error}

Rules:
- Read-only SELECT/WITH only
- Use only schema tables/columns
- One statement
- No markdown
"""


def _allowed_tables(con) -> set[str]:
    rows = con.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'main'"
    ).fetchall()
    # Exclude temporary registered DataFrame names if present.
    skip = {"raw_df", "clean_df"}
    return {r[0] for r in rows if r[0] not in skip}


def execute_sql_safely(
    con,
    sql: str,
    *,
    question: str = "",
    schema: str = "",
    dictionary: str = "",
    max_retries: int | None = None,
    timeout_seconds: float | None = None,
    allow_repair: bool = True,
) -> SQLExecutionResult:
    """
    Validate and execute SQL. On failure, optionally ask the LLM to repair
    and retry (validation always runs again). Never bypasses the validator.
    """
    max_retries = (
        max_retries
        if max_retries is not None
        else int(os.getenv("SQL_MAX_RETRIES", "2"))
    )
    timeout_seconds = (
        timeout_seconds
        if timeout_seconds is not None
        else float(os.getenv("SQL_TIMEOUT_SECONDS", "30"))
    )

    allowed = _allowed_tables(con)
    current_sql = extract_sql(sql)
    errors: list[str] = []
    retries = 0
    started = time.perf_counter()

    for attempt in range(max_retries + 1):
        if is_unanswerable(current_sql):
            return SQLExecutionResult(
                ok=False,
                sql=current_sql,
                errors=["CANNOT_ANSWER"],
                retries=retries,
                elapsed_ms=(time.perf_counter() - started) * 1000,
            )

        validation = validate_sql(current_sql, allowed_tables=allowed)
        if not validation.ok:
            err = "; ".join(validation.errors)
            errors.append(f"validation: {err}")
            if not allow_repair or attempt >= max_retries or not question:
                return SQLExecutionResult(
                    ok=False,
                    sql=current_sql,
                    errors=errors,
                    retries=retries,
                    validation=validation,
                    elapsed_ms=(time.perf_counter() - started) * 1000,
                )
            try:
                repaired = ask_llm(
                    _repair_prompt(question, schema, dictionary, current_sql, err)
                )
                current_sql = extract_sql(repaired)
                retries += 1
                continue
            except LLMError as exc:
                errors.append(f"repair_llm: {exc}")
                return SQLExecutionResult(
                    ok=False,
                    sql=current_sql,
                    errors=errors,
                    retries=retries,
                    validation=validation,
                    elapsed_ms=(time.perf_counter() - started) * 1000,
                )

        safe_sql = validation.sql
        try:
            # DuckDB connections must be queried on the thread that owns them.
            # A watchdog interrupts the query if it exceeds the timeout.
            done = threading.Event()

            def _watchdog():
                if not done.wait(timeout_seconds):
                    try:
                        con.interrupt()
                    except Exception:  # noqa: BLE001
                        pass

            watchdog = threading.Thread(target=_watchdog, daemon=True)
            watchdog.start()
            try:
                df = con.execute(safe_sql).df()
            finally:
                done.set()
            if df is None:
                raise RuntimeError("Query returned no result frame")
            return SQLExecutionResult(
                ok=True,
                sql=safe_sql,
                df=df,
                errors=errors,
                retries=retries,
                validation=validation,
                elapsed_ms=(time.perf_counter() - started) * 1000,
            )
        except Exception as exc:  # noqa: BLE001
            err = str(exc)
            errors.append(f"execution: {err}")
            if not allow_repair or attempt >= max_retries or not question:
                return SQLExecutionResult(
                    ok=False,
                    sql=safe_sql,
                    errors=errors,
                    retries=retries,
                    validation=validation,
                    elapsed_ms=(time.perf_counter() - started) * 1000,
                )
            try:
                repaired = ask_llm(
                    _repair_prompt(question, schema, dictionary, safe_sql, err)
                )
                current_sql = extract_sql(repaired)
                retries += 1
            except LLMError as llm_exc:
                errors.append(f"repair_llm: {llm_exc}")
                return SQLExecutionResult(
                    ok=False,
                    sql=safe_sql,
                    errors=errors,
                    retries=retries,
                    validation=validation,
                    elapsed_ms=(time.perf_counter() - started) * 1000,
                )

    return SQLExecutionResult(
        ok=False,
        sql=current_sql,
        errors=errors or ["Unknown SQL execution failure"],
        retries=retries,
        elapsed_ms=(time.perf_counter() - started) * 1000,
    )


def generate_and_execute(
    con,
    question: str,
    schema: str,
    dictionary: str = "",
) -> SQLExecutionResult:
    """Generate SQL from a question, then validate/execute with repair retries."""
    try:
        raw = ask_llm(build_prompt(question, schema, dictionary))
        sql = extract_sql(raw)
    except LLMError as exc:
        return SQLExecutionResult(ok=False, errors=[f"llm: {exc}"])
    return execute_sql_safely(
        con,
        sql,
        question=question,
        schema=schema,
        dictionary=dictionary,
        allow_repair=True,
    )
