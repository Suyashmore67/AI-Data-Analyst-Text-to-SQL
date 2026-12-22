"""Streamlit UI for the AI Data Analyst (Phases 1–6)."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd
import streamlit as st

from core.cleaning_suggestions import apply_suggestion, suggest_cleaning
from core.file_handler import CONVERTED_DIR, prepare_dataset
from core.ingest import add_table, load_csv
from core.models import ExecutionStatus
from core.pipeline import answer_question, build_session


st.set_page_config(page_title="AI Data Analyst", layout="wide")


def _cache_key_for_bytes(data: bytes, name: str) -> str:
    return hashlib.sha256(data + name.encode()).hexdigest()


def _ensure_session_from_path(csv_path: Path, cache_key: str):
    if (
        "analyst_session" in st.session_state
        and st.session_state.get("cache_key") == cache_key
    ):
        return st.session_state.analyst_session, st.session_state.clean_log

    con, log = load_csv(str(csv_path))
    session = build_session(con, table="data", cache_key=cache_key)
    st.session_state.analyst_session = session
    st.session_state.clean_log = log
    st.session_state.cache_key = cache_key
    st.session_state.chat = []
    st.session_state.cleaning_audit = []
    return session, log


def sidebar_data():
    st.sidebar.header("Data")
    uploaded = st.sidebar.file_uploader("Upload CSV", type=["csv"])
    extras = st.sidebar.file_uploader(
        "Additional tables (CSV)", type=["csv"], accept_multiple_files=True
    )
    use_local = st.sidebar.button("Use dataset in data/")

    csv_path = None
    cache_key = None

    if uploaded is not None:
        CONVERTED_DIR.mkdir(parents=True, exist_ok=True)
        raw = uploaded.getvalue()
        cache_key = _cache_key_for_bytes(raw, uploaded.name)
        csv_path = CONVERTED_DIR / f"upload_{cache_key[:10]}.csv"
        if not csv_path.exists():
            csv_path.write_bytes(raw)
    elif use_local:
        # Explicit "Use local dataset" click — load from data/ folder.
        try:
            path, _ = prepare_dataset()
            csv_path = Path(path)
            cache_key = f"local:{csv_path.resolve()}"
        except Exception as exc:  # noqa: BLE001
            st.sidebar.error(str(exc))
            return None, None
    elif "cache_key" in st.session_state:
        # Resume previously loaded session (uploaded or local) without re-loading.
        return st.session_state.analyst_session, st.session_state.clean_log

    if csv_path and cache_key:
        extra_sig = ""
        extra_files = []
        for extra in extras or []:
            raw = extra.getvalue()
            digest = hashlib.sha256(raw).hexdigest()[:10]
            extra_sig += digest
            table = "".join(ch if ch.isalnum() else "_" for ch in Path(extra.name).stem.lower()).strip("_")
            extra_files.append((table or "extra", raw, digest))
        cache_key = cache_key + ":" + extra_sig
        try:
            session, log = _ensure_session_from_path(csv_path, cache_key)
            existing = set(
                session.con.execute(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema='main'"
                ).df()["table_name"].tolist()
            )
            added = False
            for table, raw, digest in extra_files:
                if not table or table in ("data", "data_raw"):
                    continue
                extra_path = CONVERTED_DIR / f"{table}_{digest}.csv"
                if not extra_path.exists():
                    extra_path.write_bytes(raw)
                if table not in existing:
                    add_table(session.con, str(extra_path), table)
                    added = True
            if added:
                history = session.history
                session = build_session(session.con, table="data", cache_key=cache_key)
                session.history = history
                st.session_state.analyst_session = session
            st.sidebar.success(f"Loaded `{csv_path.name}`")
            return session, log
        except Exception as exc:  # noqa: BLE001
            st.sidebar.error(f"Failed to load data: {exc}")
            return None, None
    return None, None


def render_overview(session, log):
    tabs = st.tabs(["Preview", "Schema", "Data quality", "Dictionary", "Cleaning"])
    df = session.df_cache if session.df_cache is not None else pd.DataFrame()

    with tabs[0]:
        st.dataframe(df.head(100), use_container_width=True)
        st.caption(f"{len(df):,} rows × {df.shape[1]} columns")
    with tabs[1]:
        st.code(session.schema)
    with tabs[2]:
        st.text("\n".join(session.quality_report))
    with tabs[3]:
        st.text(session.dictionary)
    with tabs[4]:
        st.subheader("Tier 1 cleaning log")
        for item in log or ["No changes needed"]:
            st.write(f"- {item}")
        st.subheader("Tier 3 suggestions (approval required)")
        suggestions = suggest_cleaning(df, session.quality_report)
        if not suggestions:
            st.info("No Tier 3 suggestions right now.")
        for i, suggestion in enumerate(suggestions):
            with st.expander(f"{suggestion.action} ({suggestion.risk} risk)"):
                st.write(suggestion.reason)
                if suggestion.preview_sql_or_pandas:
                    st.code(suggestion.preview_sql_or_pandas)
                if st.button(f"Approve & apply #{i}", key=f"approve_{i}"):
                    new_df, audit = apply_suggestion(
                        df,
                        suggestion,
                        approved_by="streamlit_user",
                        audit_log=st.session_state.get("cleaning_audit", []),
                    )
                    # Reload DuckDB from the approved cleaned frame.
                    con = session.con
                    con.execute('DROP TABLE IF EXISTS "data"')
                    con.register("approved_df", new_df)
                    con.execute('CREATE TABLE "data" AS SELECT * FROM approved_df')
                    try:
                        con.unregister("approved_df")
                    except Exception:  # noqa: BLE001
                        pass
                    rebuilt = build_session(con, table="data", cache_key=session.cache_key + f":clean{i}")
                    rebuilt.history = session.history
                    st.session_state.analyst_session = rebuilt
                    st.session_state.cleaning_audit = audit
                    st.success("Applied. Cache rebuilt.")
                    st.rerun()
        if st.session_state.get("cleaning_audit"):
            st.subheader("Cleaning audit log")
            st.json([a.__dict__ for a in st.session_state.cleaning_audit])


def render_chat(session):
    st.subheader("Ask the AI Data Analyst")
    show_sql = st.toggle("Show SQL", value=True)
    show_python = st.toggle("Show Python", value=True)

    if "chat" not in st.session_state:
        st.session_state.chat = []

    for turn in st.session_state.chat:
        with st.chat_message("user"):
            st.write(turn["question"])
        with st.chat_message("assistant"):
            if turn.get("sql") and show_sql:
                st.code(turn["sql"], language="sql")
            if turn.get("python") and show_python:
                st.code(turn["python"], language="python")
            if turn.get("error"):
                st.error(turn["error"])
            if turn.get("df") is not None:
                st.dataframe(turn["df"], use_container_width=True)
            if turn.get("fig") is not None:
                st.plotly_chart(turn["fig"], use_container_width=True)
            if turn.get("explanation"):
                st.markdown(turn["explanation"])

    question = st.chat_input("Ask a question about your data")
    if question:
        with st.spinner("Analyzing..."):
            result, df, fig = answer_question(session, question, use_llm=True, log=True)
        turn = {"question": question, "sql": result.sql, "python": result.python_code}
        if result.status == ExecutionStatus.CLARIFY:
            turn["explanation"] = result.clarification_question
        elif result.status != ExecutionStatus.SUCCESS:
            turn["error"] = f"{result.status.value}: " + "; ".join(result.errors or ["unknown error"])
        else:
            turn["df"] = df
            turn["fig"] = fig
            if result.explanation:
                bits = [result.explanation.direct_answer]
                bits.extend(f"- {f}" for f in result.explanation.key_findings)
                if result.explanation.caveats:
                    bits.append("Caveats:")
                    bits.extend(f"- {c}" for c in result.explanation.caveats)
                turn["explanation"] = "\n".join(bits)
            if result.retries:
                turn["explanation"] = (turn.get("explanation") or "") + f"\n\n_Retries: {result.retries}_"
        st.session_state.chat.append(turn)
        st.rerun()


def main():
    st.title("AI Data Analyst")
    st.caption("Upload a dataset, inspect quality, and ask natural-language questions.")

    session, log = sidebar_data()
    if session is None:
        st.info("Upload a CSV or click **Use dataset in data/** to begin.")
        return

    render_overview(session, log)
    st.divider()
    render_chat(session)


if __name__ == "__main__":
    main()
