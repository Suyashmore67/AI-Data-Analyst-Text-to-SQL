"""Score analytical questions against gold results.

Methodology
-----------
Each question has a gold SQL statement and one expected cell.
The runner executes gold SQL on eval/fixtures (customers + orders) and checks
that cell. That is the execution baseline.

With --llm, the runner also asks the model for SQL, executes the validated
query, and scores a hit only when the same expected cell is present.
Accuracy = hits / questions. LLM failures count as misses.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import pandas as pd

from core.ingest import add_table, load_csv
from core.sql_executor import execute_sql_safely, generate_and_execute
from core.ingest import get_schema

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
QUESTIONS = ROOT / "questions.json"


def load_fixture():
    con, _ = load_csv(str(FIXTURES / "orders.csv"), table="orders")
    add_table(con, str(FIXTURES / "customers.csv"), "customers")
    schema = get_schema(con, table="orders") + "\n\n" + get_schema(con, table="customers")
    return con, schema


def _cell_matches(df: pd.DataFrame, expect: dict) -> bool:
    column = expect["column"]
    if df is None or df.empty or column not in df.columns:
        return False
    frame = df
    where = expect.get("where") or {}
    for key, value in where.items():
        if key not in frame.columns:
            return False
        frame = frame[frame[key].astype(str) == str(value)]
    if frame.empty:
        return False
    actual = frame.iloc[0][column]
    expected = expect["value"]
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        try:
            return abs(float(actual) - float(expected)) < 1e-6
        except (TypeError, ValueError):
            return False
    actual_text = str(actual)
    if hasattr(actual, "strftime"):
        actual_text = actual.strftime("%Y-%m-%d")
    return actual_text.startswith(str(expected)) or actual_text == str(expected)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", action="store_true", help="Also score model-generated SQL")
    args = parser.parse_args()
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    con, schema = load_fixture()

    gold_hits = 0
    llm_hits = 0
    for item in questions:
        gold = execute_sql_safely(con, item["gold_sql"], allow_repair=False, max_retries=0)
        gold_ok = gold.ok and _cell_matches(gold.df, item["expect"])
        gold_hits += int(gold_ok)
        line = f"Q{item['id']:02d} gold={'PASS' if gold_ok else 'FAIL'}"
        if args.llm:
            generated = generate_and_execute(con, item["question"], schema, "")
            llm_ok = generated.ok and _cell_matches(generated.df, item["expect"])
            llm_hits += int(llm_ok)
            line += f" llm={'PASS' if llm_ok else 'FAIL'}"
            if not llm_ok:
                line += f" errors={generated.errors}"
        elif not gold_ok:
            line += f" errors={gold.errors}"
        print(line)

    total = len(questions)
    print(f"\nGold SQL baseline: {gold_hits}/{total} = {100 * gold_hits / total:.1f}%")
    if args.llm:
        print(f"Generated SQL accuracy: {llm_hits}/{total} = {100 * llm_hits / total:.1f}%")
    else:
        print("Generated SQL accuracy: not run (pass --llm; requires a working API key)")


if __name__ == "__main__":
    main()
