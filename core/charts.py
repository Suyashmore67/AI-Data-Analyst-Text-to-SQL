"""Chart specification generation and Plotly rendering."""
from __future__ import annotations

from typing import Optional

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from core.llm import ask_llm_json, LLMError
from core.models import ChartSpec, ChartType


def infer_chart_spec(df: pd.DataFrame, question: str = "") -> ChartSpec:
    """Heuristic chart choice from result shape when LLM is unavailable."""
    if df is None or df.empty or df.shape[1] < 1:
        return ChartSpec(chart_type=ChartType.NONE, rationale="No data to chart")

    numeric = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    non_numeric = [c for c in df.columns if c not in numeric]
    q = question.lower()

    if "histogram" in q and numeric:
        return ChartSpec(chart_type=ChartType.HISTOGRAM, x=numeric[0], title=f"Distribution of {numeric[0]}")
    if "scatter" in q and len(numeric) >= 2:
        return ChartSpec(chart_type=ChartType.SCATTER, x=numeric[0], y=numeric[1], title=f"{numeric[1]} vs {numeric[0]}")
    if "box" in q and numeric:
        return ChartSpec(chart_type=ChartType.BOX, y=numeric[0], x=non_numeric[0] if non_numeric else None)
    if "pie" in q and non_numeric and numeric:
        return ChartSpec(chart_type=ChartType.PIE, x=non_numeric[0], y=numeric[0], title=question[:80])
    if any(k in q for k in ("trend", "over time", "monthly", "daily", "line")) and non_numeric and numeric:
        return ChartSpec(chart_type=ChartType.LINE, x=non_numeric[0], y=numeric[0], title=question[:80])
    if non_numeric and numeric and len(df) <= 50:
        return ChartSpec(chart_type=ChartType.BAR, x=non_numeric[0], y=numeric[0], title=question[:80] or "Bar chart")
    if len(numeric) == 1 and len(df) <= 100 and not non_numeric:
        return ChartSpec(chart_type=ChartType.HISTOGRAM, x=numeric[0], title=f"Distribution of {numeric[0]}")
    return ChartSpec(chart_type=ChartType.NONE, rationale="Chart would not add clear value for this result shape")


def generate_chart_spec(df: pd.DataFrame, question: str, use_llm: bool = True) -> ChartSpec:
    heuristic = infer_chart_spec(df, question)
    if not use_llm or df is None or df.empty:
        return heuristic

    cols = []
    for c in df.columns:
        cols.append({
            "name": c,
            "dtype": str(df[c].dtype),
            "sample": [str(v) for v in df[c].head(3).tolist()],
        })
    prompt = f"""Propose a Plotly chart for this analytical result.
If a chart is not useful, set chart_type to none.

QUESTION: {question}
COLUMNS: {cols}
ROW_COUNT: {len(df)}
PREVIEW: {df.head(5).to_dict(orient='records')}

Supported chart_type values: bar, line, pie, scatter, histogram, box, none.
x/y/color must be actual column names when used.
"""
    try:
        spec = ask_llm_json(prompt, ChartSpec)
        return validate_chart_spec(spec, df)
    except LLMError:
        return heuristic


def validate_chart_spec(spec: ChartSpec, df: pd.DataFrame) -> ChartSpec:
    if spec.chart_type == ChartType.NONE:
        return spec
    cols = set(df.columns)
    for field_name in ("x", "y", "color"):
        value = getattr(spec, field_name)
        if value is not None and value not in cols:
            return ChartSpec(
                chart_type=ChartType.NONE,
                rationale=f"Invalid chart field {field_name}={value!r}; column not in result",
            )
    if spec.chart_type in {ChartType.BAR, ChartType.LINE, ChartType.SCATTER} and (not spec.x or not spec.y):
        return ChartSpec(chart_type=ChartType.NONE, rationale="Bar/line/scatter require x and y")
    if spec.chart_type == ChartType.PIE and (not spec.x or not spec.y):
        return ChartSpec(chart_type=ChartType.NONE, rationale="Pie requires labels (x) and values (y)")
    if spec.chart_type in {ChartType.HISTOGRAM, ChartType.BOX} and not (spec.x or spec.y):
        return ChartSpec(chart_type=ChartType.NONE, rationale="Histogram/box require a numeric column")
    return spec


def render_chart(df: pd.DataFrame, spec: ChartSpec) -> Optional[go.Figure]:
    spec = validate_chart_spec(spec, df)
    if spec.chart_type == ChartType.NONE or df is None or df.empty:
        return None

    title = spec.title or ""
    try:
        if spec.chart_type == ChartType.BAR:
            fig = px.bar(df, x=spec.x, y=spec.y, color=spec.color, title=title)
        elif spec.chart_type == ChartType.LINE:
            fig = px.line(df, x=spec.x, y=spec.y, color=spec.color, title=title)
        elif spec.chart_type == ChartType.PIE:
            fig = px.pie(df, names=spec.x, values=spec.y, title=title)
        elif spec.chart_type == ChartType.SCATTER:
            fig = px.scatter(df, x=spec.x, y=spec.y, color=spec.color, title=title)
        elif spec.chart_type == ChartType.HISTOGRAM:
            fig = px.histogram(df, x=spec.x or spec.y, color=spec.color, title=title)
        elif spec.chart_type == ChartType.BOX:
            fig = px.box(df, x=spec.x, y=spec.y or spec.x, color=spec.color, title=title)
        else:
            return None
        fig.update_layout(margin=dict(l=40, r=20, t=50, b=40))
        return fig
    except Exception:  # noqa: BLE001
        return None
