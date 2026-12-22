"""Tier 3 cleaning suggestions — never applied without explicit user approval."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

import pandas as pd

from core.models import CleaningSuggestion


@dataclass
class CleaningAuditEntry:
    timestamp: str
    action: str
    column: str | None
    approved_by: str
    details: str


@dataclass
class CleaningSession:
    suggestions: list[CleaningSuggestion] = field(default_factory=list)
    audit_log: list[CleaningAuditEntry] = field(default_factory=list)


def suggest_cleaning(df: pd.DataFrame, profile_lines: list[str] | None = None) -> list[CleaningSuggestion]:
    """Heuristic Tier-3 suggestions based on dataframe shape/quality signals."""
    suggestions: list[CleaningSuggestion] = []
    profile_text = "\n".join(profile_lines or [])

    dupes = int(df.duplicated().sum())
    if dupes > 0:
        suggestions.append(
            CleaningSuggestion(
                column=None,
                action=f"drop_exact_duplicates ({dupes} rows)",
                reason="Exact duplicate rows were detected. Removing them changes row counts and metrics.",
                risk="medium",
                preview_sql_or_pandas="df = df.drop_duplicates()",
            )
        )

    for col in df.columns:
        series = df[col]
        if pd.api.types.is_string_dtype(series) or series.dtype == object:
            lowered = series.dropna().astype(str).str.strip().str.lower()
            if not lowered.empty and lowered.nunique() < series.dropna().nunique():
                suggestions.append(
                    CleaningSuggestion(
                        column=col,
                        action="normalize_case_and_trim",
                        reason=f"Column `{col}` has case/spacing variants that may fragment categories.",
                        risk="low",
                        preview_sql_or_pandas=f"df['{col}'] = df['{col}'].astype(str).str.strip().str.title()",
                    )
                )
        if pd.api.types.is_numeric_dtype(series):
            neg = int((series.dropna() < 0).sum())
            if neg > 0 and "outlier" in profile_text.lower():
                suggestions.append(
                    CleaningSuggestion(
                        column=col,
                        action="review_negative_values",
                        reason=f"`{col}` has {neg} negative values. Confirm whether they are refunds/errors before filtering.",
                        risk="high",
                        preview_sql_or_pandas=f"df = df[df['{col}'] >= 0]",
                    )
                )
        missing = int(series.isna().sum())
        if missing and missing / max(len(df), 1) >= 0.2:
            suggestions.append(
                CleaningSuggestion(
                    column=col,
                    action="drop_rows_with_missing",
                    reason=f"`{col}` is missing in {missing} rows (>=20%). Dropping is destructive.",
                    risk="high",
                    preview_sql_or_pandas=f"df = df.dropna(subset=['{col}'])",
                )
            )
    return suggestions


def apply_suggestion(
    df: pd.DataFrame,
    suggestion: CleaningSuggestion,
    *,
    approved_by: str = "user",
    audit_log: list[CleaningAuditEntry] | None = None,
) -> tuple[pd.DataFrame, list[CleaningAuditEntry]]:
    """Apply one approved suggestion and append an audit entry."""
    out = df.copy()
    action = suggestion.action.lower()
    col = suggestion.column

    if action.startswith("drop_exact_duplicates"):
        out = out.drop_duplicates()
    elif action == "normalize_case_and_trim" and col:
        out[col] = out[col].astype(str).str.strip().str.title()
        out.loc[out[col].isin(["Nan", "None", "Null"]), col] = pd.NA
    elif action == "review_negative_values" and col:
        out = out[out[col] >= 0]
    elif action == "drop_rows_with_missing" and col:
        out = out.dropna(subset=[col])
    else:
        raise ValueError(f"Unsupported or incomplete suggestion action: {suggestion.action}")

    log = list(audit_log or [])
    log.append(
        CleaningAuditEntry(
            timestamp=datetime.now(timezone.utc).isoformat(),
            action=suggestion.action,
            column=col,
            approved_by=approved_by,
            details=suggestion.reason,
        )
    )
    return out, log
