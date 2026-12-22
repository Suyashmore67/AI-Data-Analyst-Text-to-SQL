import duckdb
import pandas as pd
import pytest

from core.charts import infer_chart_spec, validate_chart_spec, render_chart
from core.cleaner import tier1_clean
from core.explain import explain_from_results
from core.ingest import add_table, load_csv
from core.models import ChartSpec, ChartType, ExecutionStatus, IntentType
from core.pipeline import build_session, answer_question
from core.profiler import profile
from core.python_sandbox import run_python_analysis, static_validate_code
from core.sql_executor import execute_sql_safely


def test_empty_dataframe_profiler():
    df = pd.DataFrame({"id": [], "val": []})
    con = duckdb.connect()
    con.register("empty_t", df)
    con.execute('CREATE TABLE "empty_t" AS SELECT * FROM empty_t')
    report = profile(con, table="empty_t")
    assert any("empty" in r.lower() or "0" in r for r in report)


def test_explain_empty_dataframe():
    df = pd.DataFrame()
    explanation = explain_from_results("What is the revenue?", df, use_llm=False)
    assert explanation.direct_answer
    assert "no rows" in explanation.direct_answer.lower()


def test_chart_spec_all_types():
    df = pd.DataFrame({
        "category": ["A", "B", "C"],
        "metric": [10.0, 20.0, 30.0],
        "date_col": pd.date_range("2023-01-01", periods=3),
    })

    # Bar chart
    bar = infer_chart_spec(df, "show bar chart of metric by category")
    assert bar.chart_type == ChartType.BAR

    # Line chart
    line = infer_chart_spec(df, "plot trend over time date_col metric")
    assert line.chart_type in {ChartType.LINE, ChartType.BAR}

    # Pie chart
    pie = ChartSpec(chart_type=ChartType.PIE, x="category", y="metric")
    assert validate_chart_spec(pie, df).chart_type == ChartType.PIE
    fig = render_chart(df, pie)
    assert fig is not None


def test_python_sandbox_timeout():
    df = pd.DataFrame({"x": [1, 2, 3]})
    infinite_loop = "while True:\n    pass"
    res = run_python_analysis(df, infinite_loop, timeout_seconds=1.0)
    assert not res.ok
    assert res.timed_out


def test_sql_executor_blocks_ddl_and_handles_bad_syntax():
    con = duckdb.connect()
    con.execute("CREATE TABLE test_tbl (id INT, val VARCHAR)")
    con.execute("INSERT INTO test_tbl VALUES (1, 'hello'), (2, 'world')")

    # Reject drop
    bad_res = execute_sql_safely(con, "DROP TABLE test_tbl")
    assert not bad_res.ok

    # Syntax error
    syntax_res = execute_sql_safely(con, "SELCT * FRM test_tbl")
    assert not syntax_res.ok
    assert any("syntax" in e.lower() or "error" in e.lower() or "validation" in e.lower() for e in syntax_res.errors)


def test_pipeline_general_overview():
    con = duckdb.connect()
    df = pd.DataFrame({"user_id": [1, 2, 3], "spend": [50.0, 150.0, 20.0]})
    con.register("df", df)
    con.execute('CREATE TABLE "users" AS SELECT * FROM df')
    session = build_session(con, table="users")

    result, out_df, fig = answer_question(session, "What does this dataset contain?", use_llm=False)
    assert result.status == ExecutionStatus.SUCCESS
    assert result.intent == IntentType.GENERAL
    assert result.explanation is not None
    assert "users" in result.explanation.direct_answer
