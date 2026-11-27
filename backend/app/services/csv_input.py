import csv
import io
import math
import re
from collections import Counter

import pandas as pd

from app.core.config import settings
from app.core.errors import AuditError

MAX_ROWS = 50_000
MAX_COLUMNS = 100
MAX_CELLS = 1_000_000
MAX_FIELD_CHARS = 16_384
PROFILE_ROWS = 1_000
MAX_FEATURE_LEVELS = 250
MAX_ENCODED_CELLS = 2_000_000

csv.field_size_limit(MAX_FIELD_CHARS)
IDENTIFIER = re.compile(r"(^|[^a-z])(id|uuid|guid|name|email|zip(?:code)?|postal(?:code)?)([^a-z]|$)", re.I)
POST_OUTCOME = re.compile(r"(^|_)(post|after|final|later|result|outcome|recid)(_|$)", re.I)


def read_upload(file) -> bytes:
    if not (file.filename or "").lower().endswith(".csv"):
        raise AuditError("file_extension", "Choose a CSV file.", "file", "Use a .csv extension.")
    data = file.file.read(settings.PARITY_MAX_UPLOAD_BYTES + 1)
    if len(data) > settings.PARITY_MAX_UPLOAD_BYTES:
        raise AuditError("upload_too_large", "The CSV exceeds the configured upload limit.", "file",
                         "Export fewer rows or columns.", 413)
    return data


def inspect_csv(data: bytes, *, sample_limit: int | None = None) -> tuple[pd.DataFrame, bool]:
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AuditError("csv_encoding", "The file is not valid UTF-8.", "file",
                         "Save the file as a UTF-8 CSV.") from exc
    if "\0" in content:
        raise AuditError("csv_encoding", "The file contains an invalid null character.", "file",
                         "Save as UTF-8 rather than UTF-16 or a binary spreadsheet.")
    reader = csv.reader(io.StringIO(content, newline=""), strict=True)
    try:
        header = next((row for row in reader if any(cell.strip() for cell in row)), [])
        columns = [cell.strip() for cell in header]
        if not columns or any(not col or len(col) > 256 or any(ord(c) < 32 for c in col) for col in columns):
            raise AuditError("csv_header", "The CSV needs a nonblank, single-line name for every column.", "file")
        duplicates = [name for name, count in Counter(columns).items() if count > 1]
        if duplicates:
            raise AuditError("duplicate_headers", "The CSV has duplicate column names.", "file",
                             "Rename the repeated headers and upload again.", extra={"duplicate_columns": duplicates})
        if len(columns) > MAX_COLUMNS:
            raise AuditError("too_many_columns", f"Use at most {MAX_COLUMNS} columns.", "file", status=413)
        rows = []
        exact = True
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            if len(row) != len(columns):
                raise AuditError("csv_row_width", f"CSV record ending on line {reader.line_num} has the wrong number of cells.",
                                 "file", "Quote cells containing commas and check for extra separators.")
            if sample_limit is not None and len(rows) >= sample_limit:
                exact = False
                break
            if len(rows) >= min(MAX_ROWS, MAX_CELLS // len(columns)):
                raise AuditError("csv_row_limit", "The CSV exceeds the processing limit for its width.", "file",
                                 "Export fewer rows or columns.", 413)
            rows.append([cell if cell.strip() else None for cell in row])
    except csv.Error as exc:
        raise AuditError("invalid_csv", f"Could not parse CSV near line {reader.line_num}.", "file",
                         "Check quoting and avoid cells longer than 16,384 characters.") from exc
    if not rows:
        raise AuditError("empty_csv", "The CSV contains no data rows.", "file", "Add data below the header.")
    return pd.DataFrame(rows, columns=columns, dtype=object), exact


def finite_number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (ValueError, TypeError, OverflowError):
        return None


def numeric_column(series: pd.Series) -> bool:
    values = series.dropna().unique()
    return len(values) > 0 and all(
        not re.match(r"^[+-]?0\d", str(value).strip()) and finite_number(value) is not None
        for value in values
    )


def column_profile(series: pd.Series, *, max_values: int = 24) -> dict:
    counts = series.value_counts(dropna=True)
    distinct = len(counts)
    nonempty = int(counts.sum())
    name = str(series.name)
    numeric = numeric_column(series)
    alerts = []
    if IDENTIFIER.search(name) or (
        not numeric and nonempty >= 10 and distinct >= nonempty * 0.9 and
        (distinct >= MAX_FEATURE_LEVELS or any(len(str(v)) >= 12 or " " in str(v) for v in counts.index[:24]))
    ):
        alerts.append("likely_identifier_or_free_text")
    if POST_OUTCOME.search(name):
        alerts.append("possible_post_outcome")
    return {
        "type": "numeric" if numeric else "categorical",
        "distinct": distinct,
        "missing": int(series.isna().sum()),
        "values": [{"value": str(value), "count": int(count)} for value, count in counts.head(max_values).items()
                   if len(str(value)) <= 512],
        "alerts": alerts,
    }


def preview_csv(data: bytes) -> dict:
    frame, exact = inspect_csv(data, sample_limit=PROFILE_ROWS)
    return {
        "columns": frame.columns.tolist(),
        "shape": {"rows": len(frame) if exact else None, "cols": len(frame.columns)},
        "profiled_rows": len(frame),
        "preview": [
            {key: value[:300] if isinstance(value, str) else None for key, value in row.items()}
            for row in frame.head(5).to_dict(orient="records")
        ],
        "profiles": {name: column_profile(frame[name]) for name in frame.columns},
    }
