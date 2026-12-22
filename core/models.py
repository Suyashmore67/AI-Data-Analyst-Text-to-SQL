"""Pydantic models for structured LLM outputs and pipeline results."""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class IntentType(str, Enum):
    SQL = "sql"
    PYTHON = "python"
    CHART = "chart"
    GENERAL = "general"
    CLARIFY = "clarify"


class IntentClassification(BaseModel):
    intent: IntentType
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)
    needs_chart: bool = False
    clarification_question: Optional[str] = None
    rationale: str = ""


class SQLGeneration(BaseModel):
    sql: str
    cannot_answer: bool = False
    assumptions: list[str] = Field(default_factory=list)

    @field_validator("sql")
    @classmethod
    def strip_sql(cls, value: str) -> str:
        return value.strip().rstrip(";")


class PythonGeneration(BaseModel):
    code: str
    cannot_answer: bool = False
    assumptions: list[str] = Field(default_factory=list)

    @field_validator("code")
    @classmethod
    def strip_code(cls, value: str) -> str:
        return value.strip()


class ChartType(str, Enum):
    BAR = "bar"
    LINE = "line"
    PIE = "pie"
    SCATTER = "scatter"
    HISTOGRAM = "histogram"
    BOX = "box"
    NONE = "none"


class ChartSpec(BaseModel):
    chart_type: ChartType = ChartType.NONE
    title: str = ""
    x: Optional[str] = None
    y: Optional[str] = None
    color: Optional[str] = None
    aggregation: Optional[str] = None
    rationale: str = ""


class AnalysisResponse(BaseModel):
    direct_answer: str
    key_findings: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    business_implications: list[str] = Field(default_factory=list)


class CleaningSuggestion(BaseModel):
    column: Optional[str] = None
    action: str
    reason: str
    risk: Literal["low", "medium", "high"] = "medium"
    preview_sql_or_pandas: Optional[str] = None


class ExecutionStatus(str, Enum):
    SUCCESS = "success"
    VALIDATION_ERROR = "validation_error"
    EXECUTION_ERROR = "execution_error"
    TIMEOUT = "timeout"
    CANNOT_ANSWER = "cannot_answer"
    CLARIFY = "clarify"
    LLM_ERROR = "llm_error"


class PipelineResult(BaseModel):
    question: str
    intent: IntentType
    sql: Optional[str] = None
    python_code: Optional[str] = None
    status: ExecutionStatus
    retries: int = 0
    errors: list[str] = Field(default_factory=list)
    result_preview: Optional[list[dict[str, Any]]] = None
    result_shape: Optional[tuple[int, int]] = None
    chart_spec: Optional[ChartSpec] = None
    explanation: Optional[AnalysisResponse] = None
    clarification_question: Optional[str] = None
    execution_ms: Optional[float] = None
    metadata: dict[str, Any] = Field(default_factory=dict)
