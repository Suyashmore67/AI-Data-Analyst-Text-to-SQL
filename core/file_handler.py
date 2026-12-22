
from pathlib import Path
import pandas as pd
import shutil

DATA_DIR = Path("data")
CONVERTED_DIR = DATA_DIR / "converted"

SUPPORTED_FORMATS = {
    ".csv", ".xlsx", ".xls", ".json", ".parquet", ".txt"
}


def convert_to_csv(file_path, output_dir=None):
    file_path = Path(file_path)
    output_dir = Path(output_dir) if output_dir is not None else CONVERTED_DIR
    output_dir.mkdir(parents=True, exist_ok=True)

    ext = file_path.suffix.lower()

    if ext not in SUPPORTED_FORMATS:
        raise ValueError(f"Unsupported file format: {ext}")

    output_file = output_dir / f"{file_path.stem}.csv"

    # Avoid converting an output file into itself
    if file_path.resolve() == output_file.resolve():
        return output_file

    if ext == ".csv":
        shutil.copy2(file_path, output_file)

    elif ext in {".xlsx", ".xls"}:
        sheets = pd.read_excel(file_path, sheet_name=None)     # all sheets
        frames = list(sheets.values())
        if len(frames) > 1 and all(list(f.columns) == list(frames[0].columns) for f in frames):
            df = pd.concat(frames, ignore_index=True)
            print(f"Merged {len(frames)} sheets with identical columns")
        else:
            df = frames[0]
            if len(frames) > 1:
                print(f"Warning: {len(frames)} sheets with different columns, using only the first")
        df.to_csv(output_file, index=False)

    elif ext == ".json":
        df = pd.read_json(file_path)
        df.to_csv(output_file, index=False)

    elif ext == ".parquet":
        df = pd.read_parquet(file_path)
        df.to_csv(output_file, index=False)

    elif ext == ".txt":
        df = pd.read_csv(file_path, sep=None, engine="python")
        df.to_csv(output_file, index=False)

    print(f"Converted successfully: {file_path.name} -> {output_file}")
    return output_file


def prepare_dataset(data_dir=None):
    data_path = Path(data_dir) if data_dir is not None else DATA_DIR
    data_path.mkdir(parents=True, exist_ok=True)

    # Ignore folders, temporary Excel files, and converted outputs
    files = [
        file for file in data_path.iterdir()
        if file.is_file()
        and file.suffix.lower() in SUPPORTED_FORMATS
        and not file.name.startswith("~$")
    ]

    if not files:
        raise FileNotFoundError("No supported dataset found in data/.")

    if len(files) > 1:
        names = ", ".join(file.name for file in files)
        raise ValueError(
            f"Multiple datasets found: {names}. "
            "Keep one source dataset in data/."
        )

    output_file = convert_to_csv(files[0])

    return output_file, f"Dataset ready: {output_file.name}"
