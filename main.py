import pandas as pd

pd.options.display.float_format = "{:,.2f}".format

from core.file_handler import prepare_dataset
from core.ingest import load_csv
from core.pipeline import answer_question, build_session
from core.models import ExecutionStatus


def setup():
    """Find the dataset, convert it, clean it, load it, and build session context."""
    csv_path, message = prepare_dataset()
    print(message)

    con, log = load_csv(str(csv_path))
    session = build_session(con, table="data", cache_key=str(csv_path))

    print("\nCleaning log:")
    for item in log or ["No changes needed"]:
        print(" -", item)
    print("\n" + "\n".join(session.quality_report))
    print("\n" + session.schema)
    return session


def main():
    try:
        session = setup()
    except (FileNotFoundError, ValueError) as e:
        print("Setup error:", e)
        return

    show_sql = True
    print("\nCommands: 'quit', 'sql on', 'sql off'")

    while True:
        question = input("\nAsk a question (or 'quit'): ").strip()
        if not question:
            continue
        lower = question.lower()
        if lower in ("quit", "exit"):
            break
        if lower == "sql on":
            show_sql = True
            print("Show SQL: ON")
            continue
        if lower == "sql off":
            show_sql = False
            print("Show SQL: OFF")
            continue

        result, df, fig = answer_question(session, question, use_llm=True, log=True)

        if result.status == ExecutionStatus.CLARIFY:
            print(result.clarification_question)
            continue

        if show_sql and result.sql:
            print("\nGenerated SQL:\n", result.sql)
            if result.retries:
                print(f"(retries: {result.retries})")
        if result.python_code:
            print("\nGenerated Python:\n", result.python_code)

        if result.status != ExecutionStatus.SUCCESS:
            print("Status:", result.status.value)
            for err in result.errors:
                print(" -", err)
            continue

        if df is not None:
            print(f"\n{len(df)} row(s)")
            print(df.head(20).to_string(index=False))
        if fig is not None:
            # CLI cannot render Plotly; Streamlit app will. Save optional HTML.
            out = "last_chart.html"
            fig.write_html(out)
            print(f"\nChart saved to {out}")
        if result.explanation:
            print("\nExplanation:")
            print(result.explanation.direct_answer)
            for finding in result.explanation.key_findings:
                print(" -", finding)
            if result.explanation.caveats:
                print("Caveats:")
                for caveat in result.explanation.caveats:
                    print(" -", caveat)


if __name__ == "__main__":
    main()
