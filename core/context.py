"""Select relevant schema/dictionary context for a question instead of dumping everything."""
from __future__ import annotations

import re
from typing import Any


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", text.lower()) if len(t) > 1}


def select_relevant_columns(
    question: str,
    column_profiles: list[dict[str, Any]],
    max_columns: int = 12,
) -> list[dict[str, Any]]:
    q_tokens = _tokenize(question)
    scored: list[tuple[float, dict[str, Any]]] = []
    for profile in column_profiles:
        name = profile["name"]
        name_tokens = set(name.lower().replace("-", "_").split("_"))
        score = 0.0
        if name.lower() in q_tokens:
            score += 5
        score += 2 * len(name_tokens & q_tokens)
        # Soft boost for dates/metrics when question mentions time/total/average.
        dtype = str(profile.get("dtype", ""))
        if any(t in q_tokens for t in ("date", "month", "year", "daily", "weekly", "trend")):
            if dtype.startswith(("DATE", "TIMESTAMP")) or "date" in name.lower():
                score += 2
        if any(t in q_tokens for t in ("total", "sum", "average", "avg", "mean", "revenue", "amount", "count")):
            if dtype.split("(")[0] in {
                "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "FLOAT", "DOUBLE", "DECIMAL"
            }:
                score += 1
        # Tiny baseline so we still return something useful for vague questions.
        score += 0.1
        scored.append((score, profile))

    scored.sort(key=lambda x: x[0], reverse=True)
    selected = [p for s, p in scored if s >= 1.0][:max_columns]
    if not selected:
        selected = [p for _, p in scored[: min(8, len(scored))]]
    return selected


def format_context(
    table: str,
    selected: list[dict[str, Any]],
    dictionary_text: str = "",
    relationships: list[str] | None = None,
) -> str:
    lines = [f"Relevant context for table `{table}`:", "Columns:"]
    for p in selected:
        samples = ", ".join(repr(v) for v in p.get("sample_values", [])[:3]) or "n/a"
        lines.append(
            f"- {p['name']} ({p['dtype']}): missing={p.get('missing_pct', 0)}%, "
            f"unique={p.get('unique_count', '?')}, samples=[{samples}]"
        )
        for issue in p.get("issues") or []:
            lines.append(f"  quality: {issue}")
    if relationships:
        lines.append("Relationships:")
        lines.extend(f"- {r}" for r in relationships)
    if dictionary_text.strip():
        # Keep dictionary truncated to avoid prompt bloat.
        lines.append("Dictionary excerpt:")
        lines.append(dictionary_text.strip()[:2500])
    return "\n".join(lines)


def build_question_context(
    question: str,
    table: str,
    column_profiles: list[dict[str, Any]],
    dictionary_text: str = "",
    relationships: list[str] | None = None,
) -> str:
    selected = select_relevant_columns(question, column_profiles)
    return format_context(table, selected, dictionary_text, relationships)
