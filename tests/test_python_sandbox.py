import pandas as pd

from core.python_sandbox import run_python_analysis, static_validate_code


def test_static_validation_blocks_open():
    errors = static_validate_code("open('x.txt')\nresult = df")
    assert errors


def test_sandbox_runs_safe_pandas_code():
    df = pd.DataFrame({"a": [1, 2, 3], "b": [3, 2, 1]})
    code = """
import pandas as pd
result = pd.DataFrame({
    'corr': [df['a'].corr(df['b'])]
})
"""
    out = run_python_analysis(df, code, timeout_seconds=20)
    assert out.ok, out.errors
    assert out.df is not None
    assert "corr" in out.df.columns


def test_sandbox_rejects_forbidden_import():
    df = pd.DataFrame({"a": [1]})
    code = "import os\nresult = df"
    out = run_python_analysis(df, code)
    assert not out.ok
