# AI-Powered Data Analyst

[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![DuckDB](https://img.shields.io/badge/Engine-DuckDB-FFF000?logo=duckdb&logoColor=black)](https://duckdb.org/)
[![SQLGlot](https://img.shields.io/badge/SQL%20AST%20Guard-SQLGlot-orange)](https://github.com/tobymao/sqlglot)
[![Gemini](https://img.shields.io/badge/LLM-Google%20GenAI-4285F4?logo=google&logoColor=white)](https://ai.google.dev/)
[![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![Plotly](https://img.shields.io/badge/Charts-Plotly-3F4F75?logo=plotly&logoColor=white)](https://plotly.com/)
[![Tests](https://img.shields.io/badge/Tests-26%2F26%20Passing-2EA44F)](tests/)
[![Gold Eval](https://img.shields.io/badge/Gold%20SQL%20Baseline-26%2F26%20(100%25)-2EA44F)](eval/)

An end-to-end **AI-Powered Data Analyst** designed to work with **arbitrary, unknown tabular datasets** (CSV, Excel, JSON, Parquet) through natural language. Rather than letting an LLM guess numbers from raw rows, the system compiles user questions into **AST-validated DuckDB SQL** or **sandboxed Pandas/NumPy code**, executes against real data with bounded self-repair, renders interactive **Plotly** visualizations, and generates explanations **strictly grounded in execution outputs**.

---

## Key Engineering Highlights

- **Zero-Hallucination Grounding**: The LLM never computes metrics directly or speculates about unqueried data. Every number in the final explanation is derived strictly from the executed query/script output (`core/explain.py`), with deterministic fallbacks when results are empty or an LLM call fails.
- **3-Tier Conservative Data Cleaning**:
  - **Dual-Table Preservation (`data_raw` vs. `data`)**: Raw ingested files remain untouched in `data_raw`, while `data` holds the cleaned analytical copy.
  - **Tier 1 (`core/cleaner.py`)**: Non-destructive auto-fixes (`snake_case` column normalization, whitespace trimming, textual null marker normalization such as `'N/A'`/`'-'`, date coercion, float-encoded ID cleanup) with a full audit log. Never silently drops duplicate rows.
  - **Tier 2 (`core/profiler.py` & `core/dictionary.py`)**: Automated missingness, cardinality, summary percentiles, case/spacing variants, negative-value warnings, and optional user data dictionary merging.
  - **Tier 3 (`core/cleaning_suggestions.py`)**: High-impact operations (deduplication, negative-value filtering, dropping high-missingness rows) are surfaced as risk-tagged suggestions that execute **only upon explicit human approval**, tracked in a timestamped audit log.
- **Hybrid Intent Routing (`core/intent.py`)**: Routes each question across `sql`, `python`, `chart`, `general`, and `clarify` using instant regex heuristics with structured Pydantic LLM refinement—catching ambiguous prompts (e.g., *"Show the performance"*) before wasting compute.
- **Schema Pruning & Multi-Turn Context (`core/context.py`, `core/pipeline.py`)**: Scores columns by question-token overlap and data type cues instead of stuffing wide schemas into prompts, while preserving a sliding window of prior turns for contextual follow-up questions.
- **Defense-in-Depth Execution Security**:
  - **SQL AST Gate (`core/sql_validator.py`)**: Uses `sqlglot` AST parsing (not fragile regex alone) to enforce single-statement, read-only `SELECT` / CTE / set operations, verify referenced tables against DuckDB's catalog allowlist, block DDL/DML/PRAGMA/COPY, and inject `LIMIT 500`.
  - **Bounded Self-Repair (`core/sql_executor.py`)**: Captures DuckDB binder/runtime/validation errors and feeds them back to the LLM for up to `2` repair retries, re-validating every repaired query through the AST gate.
  - **Subprocess Python Sandbox (`core/python_sandbox.py`)**: Executes statistical Pandas/NumPy code in an isolated child process with AST import allowlisting (`pandas`, `numpy`, `math`, `statistics`, etc.), blocked dangerous calls (`open`, `exec`, `eval`, `__import__`, dunder attributes), restricted `__builtins__`, Parquet data exchange, and configurable execution timeouts (`15s` default).
- **Resilient LLM Abstraction (`core/llm.py`)**: Built on the `google-genai` SDK with structured Pydantic JSON enforcement (`ask_llm_json`) and automatic model fallback cascading across Gemini Flash tiers (`gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-3.8-flash`, `gemini-3.5-flash`) on `404` deprecations and `503` demand spikes.

---

## System Architecture

```text
                DATA SOURCE (CSV / XLSX / XLS / JSON / Parquet / TXT)
                                         │
                                         ▼
           1. INGESTION & TIER-1 CLEANING (core/file_handler.py, ingest.py, cleaner.py)
              └─ Dual tables in DuckDB: "<table_raw>" (untouched) & "<table>" (cleaned)
                                         │
                                         ▼
           2. PROFILING & DATA DICTIONARY (core/profiler.py, dictionary.py, cleaning_suggestions.py)
              └─ Tier-2 quality report + Tier-3 human-in-the-loop cleaning suggestions
                                         │
                                         ▼
                            NATURAL LANGUAGE QUESTION
                                         │
                                         ▼
                        3. INTENT ROUTER (core/intent.py)
              ┌──────────────┬───────────────┬──────────────┬──────────────┐
             SQL           Python          Chart         General        Clarify
              │              │               │              │              │
              ▼              ▼               │              ▼              ▼
       4. SCHEMA PRUNING & CONTEXT           │        Schema/Quality   Ask User for
          (core/context.py + history)        │          Overview       Clarification
              │              │               │
              ▼              ▼               │
       5. STRUCTURED CODE GENERATION ◄───────┘
          (core/sql_gen.py / python_sandbox.py via core/llm.py)
              │              │
              ▼              ▼
       6. VALIDATION & SAFETY LAYER
          ├─ SQL:    sqlglot AST read-only check + table allowlist + LIMIT 500
          └─ Python: AST whitelist + forbidden call/dunder block + restricted builtins
              │              │
              ▼              ▼
       7. EXECUTION ENGINE (bounded self-repair loop for SQL; isolated subprocess for Python)
              │
              ▼
       8. RESULT PROCESSING & CHARTING (core/charts.py -> validated Plotly figure)
              │
              ▼
       9. GROUNDED AI EXPLANATION & AUDIT LOGGING (core/explain.py, logging_eval.py)
```

---

## Tech Stack

| Layer | Technology | Role in System |
|---|---|---|
| **Language** | Python 3.11 | Core backend, pipeline orchestration, and CLI |
| **Analytical Engine** | DuckDB (`1.5.6`) | Embedded OLAP columnar SQL engine with zero-copy DataFrame interop |
| **SQL AST Security** | SQLGlot (`30.35.0`) | Dialect-aware SQL parsing, read-only enforcement, and `LIMIT` injection |
| **LLM & Schemas** | Google GenAI SDK (`3.6.1`), Pydantic (`2.14.4`) | Gemini model cascading and strict structured JSON validation |
| **Data Processing** | Pandas (`2.3.3`), NumPy (`1.26.4`), PyArrow (`17.0.0`), OpenPyXL (`3.1.5`) | Tier-1/Tier-3 transformations, Parquet sandbox IPC, Excel conversion |
| **Visualization** | Plotly (`5.19.0`) | Interactive Bar, Line, Pie, Scatter, Histogram, and Box charts |
| **Web Interface** | Streamlit (`1.44.0`) | Multi-table uploader, quality/dictionary explorer, Tier-3 approval UI, chat |
| **Testing & Eval** | Pytest (`9.2.0`), Custom Eval Harness | Unit/integration test suite + 26-question gold SQL benchmark |

---

## Getting Started

### 1. Clone the Repository

```bash
git clone <your-repository-url>
cd AI_Data_Analyst
```

### 2. Create a Virtual Environment & Install Dependencies

```bash
python -m venv venv

# Windows (PowerShell)
.\venv\Scripts\Activate.ps1

# macOS / Linux
source venv/bin/activate

pip install -r requirements.txt
```

### 3. Configure Environment Variables

Copy `.env.example` to `.env` and add your Google Gemini API key (never commit `.env`):

```bash
# Windows
copy .env.example .env

# macOS / Linux
cp .env.example .env
```

Edit `.env`:

```env
GEMINI_API_KEY=your_gemini_api_key_here
# Optional overrides:
# GEMINI_MODEL=gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.8-flash,gemini-3.5-flash
# SQL_MAX_ROWS=500
# SQL_TIMEOUT_SECONDS=30
# SQL_MAX_RETRIES=2
# PYTHON_TIMEOUT_SECONDS=15
```

> Get a Gemini API key from [Google AI Studio](https://aistudio.google.com/app/apikey).

---

## Running the Application

### Option A: Streamlit Web App (Recommended)

```bash
streamlit run app.py
```

Features inside the UI:
- **Multi-table CSV ingestion** via sidebar uploaders (with optional local dataset loader from `data/`).
- **5-Tab Dataset Inspector**: `Preview`, `Schema`, `Data quality`, `Dictionary`, and `Cleaning` (Tier-1 audit log + one-click Tier-3 human-approved fixes).
- **Interactive Analytical Chat**: Displays generated SQL/Python code toggles, formatted result tables, interactive Plotly charts, caveats, and retry counts.

### Option B: Interactive CLI

Place one dataset file (`.csv`, `.xlsx`, `.xls`, `.json`, `.parquet`, or `.txt`) inside `data/`, then run:

```bash
python main.py
```

---

## Testing & Evaluation

### Run Automated Test Suite

```bash
python -m pytest tests/ -v
```

Current verified status: **26 / 26 tests passing** across:
- `tests/test_cleaner.py` — Tier-1 null markers, column normalization, non-destructive duplicate preservation
- `tests/test_ingest_profiler.py` — CSV ingestion, schema extraction, and DuckDB profiling
- `tests/test_sql_validator.py` — Read-only AST checks, CTEs, DDL rejection, multi-statement blocking, unknown-table rejection
- `tests/test_sql_executor_and_cleaning.py` — Safe SQL execution and Tier-3 approval audit trail
- `tests/test_intent_and_charts.py` — Heuristic routing (`sql`/`python`/`chart`/`general`/`clarify`) and Plotly chart validation
- `tests/test_python_sandbox.py` — Subprocess Pandas execution, forbidden import blocking, `open()` rejection
- `tests/test_eval_and_pipeline.py` — 26-question gold SQL verification, multi-table joins, follow-up context preservation
- `tests/test_edge_cases.py` — Empty DataFrames, empty-result explanations, chart fallback behavior, syntax errors, sandbox timeouts

### Run Gold SQL Benchmark

```bash
python eval/run_eval.py
```

Current verified baseline: **`Gold SQL baseline: 26/26 = 100.0%`** across multi-tier analytical questions (aggregations, joins, date filters, CTEs, window queries, and cohort edge cases) on `eval/fixtures/`.

To benchmark live LLM SQL generation accuracy (requires a valid `GEMINI_API_KEY`):

```bash
python eval/run_eval.py --llm
```

---

## Project Structure

```text
AI_Data_Analyst/
├── app.py                        # Streamlit web application (multi-table UI, Tier-3 approval, chat)
├── main.py                       # Interactive CLI entry point
├── conftest.py                   # Pytest root path setup
├── pytest.ini                    # Pytest configuration
├── requirements.txt              # Pinned runtime and test dependencies
├── .env.example                  # Environment variable template
├── .gitignore                    # Excludes secrets, local datasets, logs, and artifacts
├── core/
│   ├── cleaner.py                # Tier-1 conservative cleaner + audit log
│   ├── cleaning_suggestions.py   # Tier-3 human-in-the-loop cleaning suggestions & audit trail
│   ├── context.py                # Token-based schema pruning & relationship context builder
│   ├── dictionary.py             # Automated column statistics + user dictionary integration
│   ├── explain.py                # Result-grounded AI explanation generator
│   ├── file_handler.py           # Multi-format dataset discovery & CSV conversion
│   ├── ingest.py                 # DuckDB connection, raw/clean table setup, schema extraction
│   ├── intent.py                 # Heuristic + LLM multi-route intent classifier
│   ├── llm.py                    # Google GenAI client, structured JSON parsing, model fallbacks
│   ├── logging_eval.py           # JSONL pipeline execution logger
│   ├── models.py                 # Pydantic schemas, enums, and pipeline state models
│   ├── pipeline.py               # End-to-end orchestrator + conversational session state
│   ├── profiler.py               # Tier-2 DuckDB data-quality report generator
│   ├── python_sandbox.py         # AST-checked isolated subprocess Python/Pandas runner
│   ├── sql_executor.py           # Safe DuckDB executor with bounded LLM self-repair retries
│   ├── sql_gen.py                # DuckDB SQL prompt engineering & extraction helpers
│   └── sql_validator.py          # SQLGlot AST validator & LIMIT safety guard
├── eval/
│   ├── fixtures/                 # Sample multi-table datasets (customers.csv, orders.csv)
│   ├── questions.json            # 26-question gold SQL benchmark suite
│   └── run_eval.py               # Gold & LLM SQL evaluation runner
└── tests/                        # 26 unit and integration tests
```

