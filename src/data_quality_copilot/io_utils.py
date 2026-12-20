"""Flexible table readers for CSV, whitespace text files and Excel workbooks.

Real exports rarely arrive as a clean UTF-8 comma-separated CSV.  This module
keeps encoding / delimiter detection explicit and testable while leaving the
business schema checks to the shipment rule packs.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import List, Sequence, Tuple

import pandas as pd

ENCODING_CANDIDATES = ("utf-8-sig", "utf-8", "gb18030", "big5", "latin-1")
DELIMITER_CANDIDATES = ",;\t|"
WHITESPACE_DELIMITER = r"\s+"
_DELIMITER_NAMES = {
    "tab": "\t",
    "\\t": "\t",
    "comma": ",",
    "semicolon": ";",
    "pipe": "|",
    "whitespace": WHITESPACE_DELIMITER,
    "space": WHITESPACE_DELIMITER,
    "spaces": WHITESPACE_DELIMITER,
    "\\s+": WHITESPACE_DELIMITER,
}


def _sample_text(path: Path, encoding: str, limit: int = 65_536) -> str:
    with Path(path).open("r", encoding=encoding, errors="strict", newline="") as fh:
        return fh.read(limit)


def detect_encoding(path: Path) -> str:
    """Return the first candidate that can decode the beginning of the file."""
    for encoding in ENCODING_CANDIDATES:
        try:
            _sample_text(Path(path), encoding)
            return encoding
        except UnicodeDecodeError:
            continue
    return "latin-1"


def _looks_whitespace_delimited(sample: str) -> bool:
    lines = [line for line in sample.splitlines() if line.strip()][:20]
    if len(lines) < 2:
        return False
    counts = {len(line.split()) for line in lines[:10]}
    return len(counts) == 1 and next(iter(counts)) > 1


def detect_delimiter(sample: str) -> str:
    if not sample.strip():
        return ","
    # A tab-separated sample also splits on whitespace; leave those to the
    # csv sniffer. Only choose whitespace when no explicit separator is present.
    if not any(sep in sample for sep in DELIMITER_CANDIDATES) and _looks_whitespace_delimited(sample):
        return WHITESPACE_DELIMITER
    try:
        return csv.Sniffer().sniff(sample, delimiters=DELIMITER_CANDIDATES).delimiter
    except csv.Error:
        return ","


def normalize_delimiter(value: str) -> str:
    if value is None:
        return "auto"
    if value == "auto":
        return value
    return _DELIMITER_NAMES.get(value.lower(), value)


def _normalize_column_names(columns: Sequence[object]) -> List[str]:
    """Strip names and make duplicates deterministic (col, col_2, ...)."""
    result: List[str] = []
    used: dict[str, int] = {}
    for index, raw in enumerate(columns):
        base = str(raw).strip() or f"column_{index + 1}"
        count = used.get(base, 0)
        used[base] = count + 1
        result.append(base if count == 0 else f"{base}_{count + 1}")
    return result


def _read_csv(
    path: Path,
    encoding: str,
    delimiter: str,
    *,
    no_header: bool,
) -> Tuple[pd.DataFrame, str, str]:
    if not path.exists():
        raise FileNotFoundError(f"找不到输入文件：{path}")
    if path.stat().st_size == 0:
        raise ValueError(f"输入文件为空：{path}")

    delimiter_requested = normalize_delimiter(delimiter)
    encoding_candidates = ENCODING_CANDIDATES if encoding == "auto" else (encoding,)
    sample_cache: dict[str, str] = {}
    last_unicode_error: UnicodeDecodeError | None = None
    allowed = set(DELIMITER_CANDIDATES) | {WHITESPACE_DELIMITER}

    for encoding_used in encoding_candidates:
        try:
            sample = sample_cache.setdefault(encoding_used, _sample_text(path, encoding_used))
        except UnicodeDecodeError as exc:
            last_unicode_error = exc
            continue

        delimiter_used = (
            detect_delimiter(sample) if delimiter_requested == "auto" else delimiter_requested
        )
        if delimiter_used not in allowed:
            raise ValueError(f"不支持的分隔符：{delimiter!r}")
        if not sample.strip():
            raise ValueError(f"输入文件没有可解析的内容：{path}")

        kwargs: dict[str, object] = {
            "dtype": str,
            "keep_default_na": False,
            "encoding": encoding_used,
            "sep": delimiter_used,
        }
        if no_header:
            kwargs["header"] = None
        if delimiter_used == WHITESPACE_DELIMITER:
            kwargs["engine"] = "python"
        try:
            frame = pd.read_csv(path, **kwargs)  # type: ignore[arg-type]
        except UnicodeDecodeError as exc:
            last_unicode_error = exc
            continue
        except pd.errors.EmptyDataError as exc:
            raise ValueError(f"输入文件没有表头或数据：{path}") from exc
        except pd.errors.ParserError as exc:
            raise ValueError(f"CSV 解析失败：{exc}") from exc

        if frame.shape[1] == 0:
            raise ValueError("CSV 没有解析出任何列")
        if no_header:
            frame.columns = [f"col_{idx + 1}" for idx in range(frame.shape[1])]
        else:
            frame.columns = _normalize_column_names(list(frame.columns))
        return frame, encoding_used, delimiter_used

    if last_unicode_error is not None:
        raise ValueError("无法解码输入文件；请用 --encoding 指定编码（如 gb18030）") from last_unicode_error
    raise ValueError("无法读取输入 CSV")


def read_csv_flexible(
    path: str | Path,
    encoding: str = "auto",
    delimiter: str = "auto",
) -> Tuple[pd.DataFrame, str, str]:
    """Backward-compatible CSV reader: returns (frame, encoding, delimiter)."""
    return _read_csv(Path(path), encoding, delimiter, no_header=False)


def read_table_flexible(
    path: str | Path,
    encoding: str = "auto",
    delimiter: str = "auto",
    *,
    no_header: bool = False,
    sheet: str | None = None,
) -> Tuple[pd.DataFrame, str, str, str]:
    """Read CSV/TSV/whitespace text or Excel (.xlsx/.xlsm).

    Returns ``(frame, encoding_used, delimiter_used, sheet_used)``.
    ``delimiter_used`` is ``"xlsx"`` for Excel input and ``""`` for CSV.
    """
    input_path = Path(path)
    suffix = input_path.suffix.lower()

    if suffix in (".xlsx", ".xlsm"):
        if not input_path.exists():
            raise FileNotFoundError(f"找不到输入文件：{input_path}")
        if input_path.stat().st_size == 0:
            raise ValueError(f"输入文件为空：{input_path}")
        sheet_arg: str | int = sheet if sheet else 0
        if isinstance(sheet_arg, str) and sheet_arg.strip().lstrip("-").isdigit():
            sheet_arg = int(sheet_arg)
        try:
            frame = pd.read_excel(
                input_path,
                sheet_name=sheet_arg,
                dtype=str,
                keep_default_na=False,
                engine="openpyxl",
                header=None if no_header else 0,
            )
        except ImportError as exc:
            raise ValueError("读取 Excel 需要 openpyxl：pip install openpyxl") from exc
        except ValueError as exc:
            raise ValueError(f"读取 Excel 失败：{exc}") from exc
        frame = frame.fillna("")
        if no_header:
            frame.columns = [f"col_{idx + 1}" for idx in range(frame.shape[1])]
        else:
            frame.columns = _normalize_column_names(list(frame.columns))
        return frame, "", "xlsx", str(sheet_arg)

    if suffix == ".xls":
        raise ValueError("旧版 .xls 暂不支持；请另存为 .xlsx 或 CSV")

    frame, encoding_used, delimiter_used = _read_csv(
        input_path, encoding, delimiter, no_header=no_header
    )
    return frame, encoding_used, delimiter_used, ""
