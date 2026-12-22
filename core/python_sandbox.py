"""
Process-isolated Python analysis runner.

LLM-generated code is never exec()'d in the main process. It runs in a
subprocess with:
- timeout
- restricted import allowlist
- no implicit access to the application environment
- dataset provided only as an injected pandas DataFrame named `df`
- result returned via a serialized output file

This is a practical sandbox for local analytics, not a hostile multi-tenant jail.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import textwrap
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import pandas as pd

from core.llm import ask_llm, LLMError
from core.models import PythonGeneration


ALLOWED_IMPORT_MODULES = {
    "math", "statistics", "json", "re", "datetime", "collections",
    "itertools", "functools", "typing",
    "pandas", "numpy",
    "pd", "np",  # aliases only if imported as modules somehow; AST checks module names
}

FORBIDDEN_CALLS = {
    "exec", "eval", "compile", "open", "__import__", "input",
    "breakpoint", "exit", "quit",
}


@dataclass
class PythonExecutionResult:
    ok: bool
    code: str = ""
    df: Optional[pd.DataFrame] = None
    display: Optional[str] = None
    errors: list[str] = field(default_factory=list)
    timed_out: bool = False
    elapsed_ms: float = 0.0


_RUNNER = r'''
import ast
import json
import sys
from pathlib import Path

ALLOWED = {
    "math", "statistics", "json", "re", "datetime", "collections",
    "itertools", "functools", "typing", "pandas", "numpy",
}
FORBIDDEN_CALLS = {"exec", "eval", "compile", "open", "__import__", "input", "breakpoint", "exit", "quit"}

data_path = Path(sys.argv[1])
code_path = Path(sys.argv[2])
out_path = Path(sys.argv[3])

source = code_path.read_text(encoding="utf-8")
tree = ast.parse(source, mode="exec")
for node in ast.walk(tree):
    if isinstance(node, ast.Import):
        for alias in node.names:
            root = alias.name.split(".")[0]
            if root not in ALLOWED:
                raise SystemExit(f"Import not allowed: {alias.name}")
    elif isinstance(node, ast.ImportFrom):
        root = (node.module or "").split(".")[0]
        if root not in ALLOWED:
            raise SystemExit(f"Import not allowed: {node.module}")
    elif isinstance(node, ast.Call):
        func = node.func
        name = getattr(func, "id", None) or getattr(func, "attr", None)
        if name in FORBIDDEN_CALLS:
            raise SystemExit(f"Forbidden call: {name}")
        # Block open() calls inside with-statements too (belt-and-suspenders).
        if name == "open":
            raise SystemExit("open() is not allowed in sandbox")

import pandas as pd
import numpy as np

df = pd.read_parquet(data_path)

def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    root = name.split(".")[0]
    if root not in ALLOWED:
        raise ImportError(f"Import not allowed: {name}")
    return __import__(name, globals, locals, fromlist, level)

# Restricted builtins
safe_builtins = {
    "abs": abs, "all": all, "any": any, "bool": bool, "dict": dict,
    "enumerate": enumerate, "float": float, "int": int, "len": len,
    "list": list, "max": max, "min": min, "print": print, "range": range,
    "round": round, "set": set, "sorted": sorted, "str": str, "sum": sum,
    "tuple": tuple, "zip": zip, "isinstance": isinstance, "type": type,
    "True": True, "False": False, "None": None,
    "__import__": _safe_import,
}
env = {"df": df, "pd": pd, "np": np, "__builtins__": safe_builtins}
exec(compile(tree, "<sandbox>", "exec"), env, env)
result = env.get("result", None)
meta = {"ok": True, "display": None, "rows": None, "cols": None}
if isinstance(result, pd.DataFrame):
    result_path = out_path.with_suffix(".parquet")
    result.to_parquet(result_path, index=False)
    meta["rows"], meta["cols"] = result.shape
    meta["result_parquet"] = str(result_path)
elif result is None:
    meta["display"] = "Code ran but did not assign `result`."
else:
    meta["display"] = repr(result)
out_path.write_text(json.dumps(meta), encoding="utf-8")
'''


def static_validate_code(code: str) -> list[str]:
    errors: list[str] = []
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        return [f"SyntaxError: {exc}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root not in {"math", "statistics", "json", "re", "datetime",
                                "collections", "itertools", "functools", "typing",
                                "pandas", "numpy"}:
                    errors.append(f"Import not allowed: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root not in {"math", "statistics", "json", "re", "datetime",
                            "collections", "itertools", "functools", "typing",
                            "pandas", "numpy"}:
                errors.append(f"Import not allowed: {node.module}")
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name in FORBIDDEN_CALLS:
                errors.append(f"Forbidden call: {name}")
        elif isinstance(node, (ast.Attribute,)) and node.attr.startswith("__"):
            errors.append(f"Dunder attribute access not allowed: {node.attr}")
    return errors


def extract_python_code(text: str) -> str:
    import re
    fenced = re.search(r"```(?:python)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if fenced:
        return fenced.group(1).strip()
    return text.strip()


PYTHON_PROMPT = """You are a senior data analyst writing SAFE pandas code.
The dataframe is already available as `df` (pandas DataFrame). numpy is available as `np`.
Write Python that assigns the final answer to a variable named `result`.
`result` should preferably be a pandas DataFrame.
You may import only: math, statistics, json, re, datetime, collections, itertools, functools, typing, pandas, numpy.
Do not access files, network, OS, subprocess, or dunder internals.
Do not use exec/eval/open.

SCHEMA CONTEXT:
{schema}

QUESTION:
{question}

Return ONLY Python code.
"""


def generate_python(question: str, schema: str) -> PythonGeneration:
    try:
        raw = ask_llm(PYTHON_PROMPT.format(schema=schema, question=question))
        code = extract_python_code(raw)
        return PythonGeneration(code=code)
    except LLMError as exc:
        return PythonGeneration(code="", cannot_answer=True, assumptions=[str(exc)])


def run_python_analysis(
    df: pd.DataFrame,
    code: str,
    timeout_seconds: float | None = None,
) -> PythonExecutionResult:
    timeout_seconds = (
        timeout_seconds
        if timeout_seconds is not None
        else float(os.getenv("PYTHON_TIMEOUT_SECONDS", "15"))
    )
    code = extract_python_code(code)
    static_errors = static_validate_code(code)
    if static_errors:
        return PythonExecutionResult(ok=False, code=code, errors=static_errors)

    with tempfile.TemporaryDirectory(prefix="ai_da_sandbox_") as tmp:
        tmp_path = Path(tmp)
        data_path = tmp_path / "input.parquet"
        code_path = tmp_path / "analysis.py"
        out_path = tmp_path / "meta.json"
        runner_path = tmp_path / "runner.py"

        df.to_parquet(data_path, index=False)
        code_path.write_text(code, encoding="utf-8")
        runner_path.write_text(textwrap.dedent(_RUNNER), encoding="utf-8")

        try:
            pythonpath = os.pathsep.join([p for p in sys.path if p])
            proc = subprocess.run(
                [sys.executable, str(runner_path), str(data_path), str(code_path), str(out_path)],
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                cwd=tmp,
                env={
                    # Minimal env; keep PATH for Windows python DLL resolution.
                    "PATH": os.environ.get("PATH", ""),
                    "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
                    "PYTHONPATH": pythonpath,
                },
            )
        except subprocess.TimeoutExpired:
            return PythonExecutionResult(
                ok=False,
                code=code,
                errors=[f"Python analysis timed out after {timeout_seconds}s"],
                timed_out=True,
            )

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
            return PythonExecutionResult(ok=False, code=code, errors=[err])

        if not out_path.exists():
            return PythonExecutionResult(ok=False, code=code, errors=["Sandbox produced no output"])

        meta = json.loads(out_path.read_text(encoding="utf-8"))
        result_df = None
        if meta.get("result_parquet"):
            result_df = pd.read_parquet(meta["result_parquet"])
        return PythonExecutionResult(
            ok=True,
            code=code,
            df=result_df,
            display=meta.get("display"),
            errors=[],
        )
