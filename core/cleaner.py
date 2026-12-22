import re
import pandas as pd

ID_TOKENS = {"id", "invoice", "stockcode", "code", "sku", "zip", "pin", "phone"}
REMOVE_DUPLICATES = False

NULL_MARKERS = {
    'null', 'NULL', 'None','none', 'nan', 'NAN','na', 'n/a', 'N/A', '','-'
}

def is_text_dtype(series: pd.Series) -> bool:
    return pd.api.types.is_string_dtype(series) or pd.api.types.is_object_dtype(series)


def clean_column_names(name : str) -> str:
    name = name.strip().lower()
    name = re.sub(r'[^a-z0-9_]', '_', name)
    return name.strip('_')

# Profiling + Cleaning layer
#       ├─ Tier 1: safe auto-fixes (types, whitespace, null markers)
#       ├─ Tier 2: data quality report
#       └─ Tier 3: suggested fixes → user approves → applied by code
def tier1_clean(df: pd.DataFrame):
    log = []

    # 1. Standardize column names : "Order_Date" -> "order_date"
    new_cols = [clean_column_names(c) for c in df.columns] # c is the temperory variable name denotes column
    if new_cols != list(df.columns):
        log.append("Standardized column names")
    df.columns = new_cols

    # 2. Text columns : trim whitespace, convert null markers to real nulls 
    for col in df.columns:      # Loops through text columns, finds "fake" null strings (like 'N/A' or 'none'), logs them, and replaces them with official Python NaN values.
        if is_text_dtype(df[col]):
            s = df[col].astype("string").str.strip()
            is_null = s.astype("string").str.lower().isin(NULL_MARKERS)
            if is_null.sum() > 0:
                log.append(f"{col}: converted {int(is_null.sum())} null markers to NULL")
            df[col] = s.mask(is_null)

    # 3. Fix types: dates and numbers stored as text
    # 1 -> Filtering the Columns
    for col in df.columns:
        if not is_text_dtype(df[col]):
            continue
        non_null = df[col].dropna()
        if non_null.empty:
            continue

        # 2 -> The Date Check
        if any(k in col for k in ("date", "time")):
            parsed = pd.to_datetime(df[col], errors="coerce")
            if parsed.notna().sum() >= 0.9 * len(non_null):
                df[col] = parsed
                log.append(f"{col}: converted to date")
                continue

        # 3 -> The Number Check
        # numeric = pd.to_numeric(non_null.str.replace(",", "", regex=False), errors="coerce")
        # if numeric.notna().mean() >= 0.95:
        #     df[col] = pd.to_numeric(df[col].str.replace(",", "", regex=False), errors="coerce")
        #     log.append(f"{col}: converted to number")

        if set(col.split("_")) & ID_TOKENS:
            continue                      # identifiers stay as text

        as_text = df[col].str.replace(",", "", regex=False)
        numeric = pd.to_numeric(as_text, errors="coerce")
        if numeric.notna().sum() == df[col].notna().sum():   # only if nothing is lost
            df[col] = numeric
            log.append(f"{col}: converted to number")

    # 4 -> Exact duplicate rows
    dupes = int(df.duplicated().sum())
    if dupes > 0:
        if REMOVE_DUPLICATES:
            df = df.drop_duplicates()
            log.append(f"Removed {dupes} exact duplicate rows")
        else:
            log.append(f"Found {dupes} exact duplicate rows (kept; they may be real repeat transactions)")

    # 5. Whole-number IDs stored as floats (13758.0 -> 13758)
    for col in df.columns:
        if set(col.split("_")) & ID_TOKENS and pd.api.types.is_float_dtype(df[col]):
            if (df[col].dropna() % 1 == 0).all():
                df[col] = df[col].astype("Int64")
                log.append(f"{col}: whole-number IDs stored as integers")
    return df, log