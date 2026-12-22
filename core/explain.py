"""Generate explanations grounded in actual execution results."""
from __future__ import annotations

import pandas as pd

from core.llm import ask_llm_json, LLMError
from core.models import AnalysisResponse


def _result_summary(df: pd.DataFrame, max_rows: int = 20) -> dict:
    if df is None:
        return {"empty": True}
    preview = df.head(max_rows)
    summary = {
        "rows": int(len(df)),
        "columns": list(df.columns),
        "preview": preview.astype(object).where(preview.notna(), None).to_dict(orient="records"),
    }
    numeric = df.select_dtypes(include="number")
    if not numeric.empty:
        summary["numeric_summary"] = numeric.describe().to_dict()
    return summary


def explain_from_results(
    question: str,
    df: pd.DataFrame | None,
    *,
    sql: str | None = None,
    quality_notes: list[str] | None = None,
    use_llm: bool = True,
) -> AnalysisResponse:
    """Explain using only the returned result table / summaries — never invent numbers."""
    if df is None or df.empty:
        return AnalysisResponse(
            direct_answer="No rows were returned for this question.",
            key_findings=[],
            caveats=(quality_notes or []) + [
                "Empty results may mean filters are outside the data range or the metric is unavailable."
            ],
        )

    summary = _result_summary(df)
    # Deterministic fallback explanation without LLM.
    findings = []
    if len(df) == 1 and df.shape[1] == 1:
        col = df.columns[0]
        findings.append(f"Single result for `{col}`: {df.iloc[0, 0]}")
    else:
        findings.append(f"Result contains {len(df)} row(s) and {df.shape[1]} column(s).")
        numeric = df.select_dtypes(include="number")
        for col in list(numeric.columns)[:3]:
            findings.append(
                f"`{col}` ranges from {numeric[col].min()} to {numeric[col].max()} "
                f"(mean {numeric[col].mean()})"
            )

    fallback = AnalysisResponse(
        direct_answer=f"Computed result for: {question}",
        key_findings=findings,
        caveats=quality_notes or [],
        business_implications=[],
    )
    if not use_llm:
        return fallback

    prompt = f"""Explain the analytical result for the user.
Use ONLY the provided result summary. Do not invent numbers, causes, or missing columns.

QUESTION: {question}
SQL_USED: {sql or 'n/a'}
RESULT_SUMMARY_JSON: {summary}
QUALITY_NOTES: {quality_notes or []}

Return JSON with:
- direct_answer: concise answer
- key_findings: list of factual findings from the result
- caveats: data-quality or interpretation limits
- business_implications: only if clearly supported by the numbers
"""
    try:
        return ask_llm_json(prompt, AnalysisResponse)
    except LLMError:
        return fallback
