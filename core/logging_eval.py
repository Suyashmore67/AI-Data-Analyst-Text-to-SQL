"""Execution logging helpers for questions, SQL/Python, retries, and status."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.models import PipelineResult


DEFAULT_LOG_PATH = Path("eval") / "execution_log.jsonl"


def log_pipeline_result(result: PipelineResult, path: Path | None = None) -> None:
    log_path = path or DEFAULT_LOG_PATH
    log_path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = result.model_dump()
    payload["logged_at"] = datetime.now(timezone.utc).isoformat()
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, default=str) + "\n")
