import json
from pathlib import Path

from core.context import select_relevant_columns
from core.dictionary import build_column_profiles
from core.ingest import add_table, load_csv
from core.pipeline import answer_question, build_session
from core.sql_executor import execute_sql_safely
from eval.run_eval import _cell_matches, load_fixture

ROOT = Path(__file__).resolve().parents[1]


def test_gold_sql_matches_expected_cells():
    questions = json.loads((ROOT / "eval" / "questions.json").read_text(encoding="utf-8"))
    assert len(questions) >= 25
    con, _ = load_fixture()
    for item in questions:
        result = execute_sql_safely(con, item["gold_sql"], allow_repair=False, max_retries=0)
        assert result.ok, (item["id"], result.errors)
        assert _cell_matches(result.df, item["expect"]), (item["id"], result.df)


def test_multi_table_join_and_context():
    con, _ = load_fixture()
    profiles = build_column_profiles(con, table="orders")
    selected = select_relevant_columns("total revenue by product", profiles)
    assert any(p["name"] == "product" for p in selected)
    result = execute_sql_safely(
        con,
        "SELECT c.region, COUNT(*) AS n FROM orders o JOIN customers c "
        "ON o.customer_id = c.customer_id GROUP BY c.region",
        allow_repair=False,
    )
    assert result.ok
    assert set(result.df["region"]) == {"North", "South", "East"}


def test_pipeline_general_and_followup_without_inventing_schema(tmp_path):
    csv_path = tmp_path / "tiny.csv"
    csv_path.write_text("city,amount\nA,1\nB,2\n", encoding="utf-8")
    con, _ = load_csv(str(csv_path))
    session = build_session(con)
    general, _, _ = answer_question(session, "What does this dataset contain?", use_llm=False, log=False)
    assert general.explanation is not None
    assert "city" in general.explanation.direct_answer
    clarify, _, _ = answer_question(session, "Show the performance", use_llm=False, log=False)
    assert clarify.clarification_question
    # A second question still sees the real schema via session, not the prior wording.
    assert "city" in session.schema


def test_add_table_rejects_unsafe_name(tmp_path):
    csv_path = tmp_path / "tiny.csv"
    csv_path.write_text("a\n1\n", encoding="utf-8")
    con, _ = load_csv(str(csv_path))
    try:
        add_table(con, str(csv_path), "bad-name")
        raised = False
    except ValueError:
        raised = True
    assert raised
