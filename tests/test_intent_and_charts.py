import pandas as pd

from core.charts import infer_chart_spec, validate_chart_spec, render_chart
from core.intent import classify_intent_heuristic
from core.models import ChartSpec, ChartType, IntentType


def test_intent_sql_vs_python_vs_chart_vs_clarify():
    assert classify_intent_heuristic("Show total revenue by region").intent == IntentType.SQL
    assert classify_intent_heuristic("Calculate correlation between spend and revenue").intent == IntentType.PYTHON
    assert classify_intent_heuristic("Plot monthly revenue trends").intent in {IntentType.CHART, IntentType.SQL}
    assert classify_intent_heuristic("What does this dataset contain?").intent == IntentType.GENERAL
    assert classify_intent_heuristic("Show the performance").intent == IntentType.CLARIFY


def test_chart_inference_and_validation():
    df = pd.DataFrame({"region": ["A", "B"], "revenue": [10, 20]})
    spec = infer_chart_spec(df, "bar chart of revenue by region")
    assert spec.chart_type in {ChartType.BAR, ChartType.LINE, ChartType.PIE}
    bad = ChartSpec(chart_type=ChartType.BAR, x="missing", y="revenue")
    fixed = validate_chart_spec(bad, df)
    assert fixed.chart_type == ChartType.NONE
    fig = render_chart(df, ChartSpec(chart_type=ChartType.BAR, x="region", y="revenue", title="t"))
    assert fig is not None
