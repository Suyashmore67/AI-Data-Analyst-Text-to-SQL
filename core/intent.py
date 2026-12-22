"""Intent classification for routing questions to SQL / Python / chart / general / clarify."""
from __future__ import annotations

import re

from core.llm import ask_llm_json, LLMError
from core.models import IntentClassification, IntentType


_CHART_HINTS = re.compile(
    r"\b(plot|chart|graph|visuali[sz]e|histogram|scatter|pie chart|bar chart|line chart|box ?plot)\b",
    re.I,
)
_PYTHON_HINTS = re.compile(
    r"\b(correlation|corr\b|regression|distribution|outlier|percentile|z-?score|"
    r"anova|t-?test|sklearn|pandas|statistically|forecast|rolling mean)\b",
    re.I,
)
_GENERAL_HINTS = re.compile(
    r"\b(what (is|does) this dataset|describe the data|data dictionary|"
    r"what columns|schema|data quality|how many columns|overview)\b",
    re.I,
)
_AMBIGUOUS = re.compile(
    r"^\s*(show|analyze|check|get|view|display)\s+(the\s+)?(performance|results|metrics|trends|data|numbers|stats|statistics)\s*\.?$",
    re.I,
)


def classify_intent_heuristic(question: str) -> IntentClassification:
    q = question.strip()
    if not q or _AMBIGUOUS.match(q) or len(q.split()) <= 3:
        return IntentClassification(
            intent=IntentType.CLARIFY,
            confidence=0.7,
            clarification_question=(
                "Could you clarify which metric, dimension, or time period you care about?"
            ),
            rationale="Question is too vague for a precise analytical query.",
        )
    if _GENERAL_HINTS.search(q):
        return IntentClassification(
            intent=IntentType.GENERAL,
            confidence=0.8,
            rationale="Asks about dataset structure/overview rather than a computation.",
        )
    needs_chart = bool(_CHART_HINTS.search(q))
    if _PYTHON_HINTS.search(q) and not re.search(r"\b(sql|query)\b", q, re.I):
        return IntentClassification(
            intent=IntentType.PYTHON,
            confidence=0.75,
            needs_chart=needs_chart,
            rationale="Looks like a statistical/Python analysis task.",
        )
    if needs_chart:
        return IntentClassification(
            intent=IntentType.CHART,
            confidence=0.75,
            needs_chart=True,
            rationale="Explicit visualization request; usually SQL + chart.",
        )
    return IntentClassification(
        intent=IntentType.SQL,
        confidence=0.7,
        needs_chart=False,
        rationale="Default analytical question suited to SQL aggregation/filtering.",
    )


def classify_intent(question: str, schema: str = "", use_llm: bool = True) -> IntentClassification:
    """Classify intent; fall back to heuristics if the LLM is unavailable."""
    heuristic = classify_intent_heuristic(question)
    if not use_llm:
        return heuristic

    prompt = f"""Classify the user question for an AI data analyst.

SCHEMA (may be truncated):
{schema[:3000]}

QUESTION:
{question}

Choose intent:
- sql: answerable with SELECT/aggregation/join SQL
- python: needs pandas/statistics beyond convenient SQL
- chart: primarily wants a visualization (often still needs SQL data first)
- general: asks what the dataset contains / quality / schema
- clarify: too ambiguous; ask a clarification question

Set needs_chart true if a chart would clearly help even for sql/python.
"""
    try:
        result = ask_llm_json(prompt, IntentClassification)
        # Keep a clarification question if model chose clarify without one.
        if result.intent == IntentType.CLARIFY and not result.clarification_question:
            result.clarification_question = heuristic.clarification_question
        return result
    except LLMError:
        return heuristic
