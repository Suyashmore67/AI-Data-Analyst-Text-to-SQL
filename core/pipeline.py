"""End-to-end question answering pipeline (SQL / Python / chart / general / clarify)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

import pandas as pd

from core.charts import generate_chart_spec, render_chart
from core.context import build_question_context
from core.dictionary import build_column_profiles, get_effective_dictionary
from core.explain import explain_from_results
from core.ingest import get_schema
from core.intent import classify_intent
from core.logging_eval import log_pipeline_result
from core.models import (
    ChartType,
    ExecutionStatus,
    IntentType,
    PipelineResult,
)
from core.profiler import profile
from core.python_sandbox import generate_python, run_python_analysis
from core.sql_executor import generate_and_execute


@dataclass
class SessionState:
    """Conversation + dataset state for follow-ups and cache invalidation."""
    con: Any
    table: str = "data"
    schema: str = ""
    dictionary: str = ""
    column_profiles: list[dict[str, Any]] = field(default_factory=list)
    quality_report: list[str] = field(default_factory=list)
    history: list[dict[str, str]] = field(default_factory=list)
    cache_key: str = ""
    df_cache: Optional[pd.DataFrame] = None


def build_session(con, table: str = "data", cache_key: str = "") -> SessionState:
    schema = get_schema(con, table=table)
    dictionary = get_effective_dictionary(con, table=table)
    column_profiles = build_column_profiles(con, table=table)
    quality_report = profile(con, table=table)
    df_cache = con.execute(f'SELECT * FROM "{table}"').df()
    return SessionState(
        con=con,
        table=table,
        schema=schema,
        dictionary=dictionary,
        column_profiles=column_profiles,
        quality_report=quality_report,
        cache_key=cache_key,
        df_cache=df_cache,
    )


def _with_history(question: str, history: list[dict[str, str]], limit: int = 4) -> str:
    if not history:
        return question
    parts = ["Previous conversation (for follow-up context only; do not invent schema):"]
    for turn in history[-limit:]:
        parts.append(f"User: {turn.get('question', '')}")
        if turn.get("summary"):
            parts.append(f"Assistant summary: {turn['summary']}")
    parts.append(f"Current question: {question}")
    return "\n".join(parts)


def _general_answer(session: SessionState) -> PipelineResult:
    findings = session.quality_report[:8]
    explanation_text = (
        f"The active table `{session.table}` has schema:\n{session.schema}\n\n"
        f"Data-quality highlights:\n" + "\n".join(findings)
    )
    from core.models import AnalysisResponse

    return PipelineResult(
        question="general",
        intent=IntentType.GENERAL,
        status=ExecutionStatus.SUCCESS,
        explanation=AnalysisResponse(
            direct_answer=explanation_text,
            key_findings=findings,
            caveats=["This overview is generated from profiled schema facts."],
        ),
        metadata={"schema": session.schema, "dictionary": session.dictionary},
    )


def answer_question(
    session: SessionState,
    question: str,
    *,
    want_chart: bool | None = None,
    use_llm: bool = True,
    log: bool = True,
) -> tuple[PipelineResult, Optional[pd.DataFrame], Any]:
    """
    Route and answer one question.
    Returns (PipelineResult, result_df, plotly_figure_or_None).
    """
    started = time.perf_counter()
    contextual_question = _with_history(question, session.history)
    intent = classify_intent(question, schema=session.schema, use_llm=use_llm)

    if intent.intent == IntentType.CLARIFY:
        result = PipelineResult(
            question=question,
            intent=intent.intent,
            status=ExecutionStatus.CLARIFY,
            clarification_question=intent.clarification_question
            or "Please clarify the metric and dimensions you want analyzed.",
            execution_ms=(time.perf_counter() - started) * 1000,
        )
        if log:
            log_pipeline_result(result)
        return result, None, None

    if intent.intent == IntentType.GENERAL:
        result = _general_answer(session)
        result.question = question
        result.execution_ms = (time.perf_counter() - started) * 1000
        session.history.append({"question": question, "summary": "Provided dataset overview"})
        if log:
            log_pipeline_result(result)
        return result, None, None

    relevant_context = build_question_context(
        question,
        session.table,
        session.column_profiles,
        dictionary_text=session.dictionary,
    )
    # Prefer compact relevant context, but keep full schema available as fallback text.
    schema_for_llm = f"{relevant_context}\n\nFULL SCHEMA:\n{session.schema}"

    result_df: Optional[pd.DataFrame] = None
    sql = None
    python_code = None
    errors: list[str] = []
    retries = 0
    status = ExecutionStatus.EXECUTION_ERROR

    if intent.intent in {IntentType.SQL, IntentType.CHART}:
        exec_result = generate_and_execute(
            session.con,
            contextual_question,
            schema_for_llm,
            session.dictionary,
        ) if use_llm else None

        if exec_result is None:
            # Offline path for tests: caller can inject SQL separately; mark LLM required.
            result = PipelineResult(
                question=question,
                intent=intent.intent,
                status=ExecutionStatus.LLM_ERROR,
                errors=["LLM disabled; SQL generation unavailable"],
            )
            return result, None, None

        sql = exec_result.sql
        retries = exec_result.retries
        errors = list(exec_result.errors)
        if exec_result.ok:
            result_df = exec_result.df
            status = ExecutionStatus.SUCCESS
        elif errors and errors[-1] == "CANNOT_ANSWER":
            status = ExecutionStatus.CANNOT_ANSWER
        elif any(e.startswith("validation:") for e in errors) and not exec_result.ok:
            status = ExecutionStatus.VALIDATION_ERROR
        else:
            status = ExecutionStatus.EXECUTION_ERROR

    elif intent.intent == IntentType.PYTHON:
        generation = generate_python(contextual_question, schema_for_llm)
        python_code = generation.code
        if generation.cannot_answer or not python_code:
            status = ExecutionStatus.LLM_ERROR
            errors.extend(generation.assumptions or ["Python generation failed"])
        else:
            py_result = run_python_analysis(session.df_cache, python_code)
            errors.extend(py_result.errors)
            if py_result.ok:
                result_df = py_result.df
                status = ExecutionStatus.SUCCESS
                if result_df is None and py_result.display:
                    result_df = pd.DataFrame({"result": [py_result.display]})
            elif py_result.timed_out:
                status = ExecutionStatus.TIMEOUT
            else:
                status = ExecutionStatus.EXECUTION_ERROR
    else:
        status = ExecutionStatus.EXECUTION_ERROR
        errors.append(f"Unhandled intent: {intent.intent}")

    chart_spec = None
    fig = None
    needs_chart = want_chart if want_chart is not None else (intent.needs_chart or intent.intent == IntentType.CHART)
    if status == ExecutionStatus.SUCCESS and result_df is not None and needs_chart:
        chart_spec = generate_chart_spec(result_df, question, use_llm=use_llm)
        if chart_spec.chart_type != ChartType.NONE:
            fig = render_chart(result_df, chart_spec)

    explanation = None
    if status == ExecutionStatus.SUCCESS:
        explanation = explain_from_results(
            question,
            result_df,
            sql=sql,
            quality_notes=session.quality_report[:5],
            use_llm=use_llm,
        )

    preview = None
    shape = None
    if result_df is not None:
        shape = tuple(result_df.shape)
        preview = (
            result_df.head(20)
            .astype(object)
            .where(result_df.head(20).notna(), None)
            .to_dict(orient="records")
        )

    result = PipelineResult(
        question=question,
        intent=intent.intent,
        sql=sql,
        python_code=python_code,
        status=status,
        retries=retries,
        errors=errors,
        result_preview=preview,
        result_shape=shape,
        chart_spec=chart_spec,
        explanation=explanation,
        execution_ms=(time.perf_counter() - started) * 1000,
        metadata={"relevant_context": relevant_context},
    )
    session.history.append(
        {
            "question": question,
            "summary": (explanation.direct_answer if explanation else status.value)[:300],
        }
    )
    if log:
        log_pipeline_result(result)
    return result, result_df, fig
