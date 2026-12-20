"""Schema-free profiling for arbitrary CSV files.

This module deliberately does *not* guess business rules.  It describes the
shape, missingness, duplication, type readability and distribution of an
arbitrary table so a human can decide what should be cleaned.  The shipment
rule pack uses the same idea but adds a governed 18-column schema on top.
"""
from __future__ import annotations

import math
import re
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .cleaning import parse_numeric
from .reference import MISSING_TOKENS, VERSION

GENERIC_MISSING_TOKENS = frozenset(set(MISSING_TOKENS) | {"nil"})

_DATE_NAME_RE = re.compile(r"(?:date|time|day|month|year|日期|时间|日|月|年)", re.IGNORECASE)
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")

_SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2, "info": 3}


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _dedupe_columns(columns: List[Any]) -> List[str]:
    result: List[str] = []
    used: Dict[str, int] = {}
    for index, raw in enumerate(columns):
        base = str(raw).strip() or f"column_{index + 1}"
        count = used.get(base, 0)
        used[base] = count + 1
        result.append(base if count == 0 else f"{base}_{count + 1}")
    return result


def normalize_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Trim column names and cells; keep every value as text."""
    if df is None:
        raise ValueError("Input dataframe is None")
    if df.shape[1] == 0:
        raise ValueError("CSV 没有解析出任何列")
    work = df.copy()
    work.columns = _dedupe_columns(list(work.columns))
    for col in work.columns:
        work[col] = work[col].astype(str).str.strip()
    return work


def _missing_mask(work: pd.DataFrame) -> pd.DataFrame:
    return work.apply(lambda col: col.str.casefold().isin(GENERIC_MISSING_TOKENS))


def _numeric_stats(series: pd.Series) -> Tuple[pd.Series, Dict[str, Any]]:
    parsed = parse_numeric(series)
    numeric = pd.to_numeric(parsed, errors="coerce")
    finite = numeric[np.isfinite(numeric)]
    valid = int(len(finite))
    invalid = int(len(series) - valid)
    if valid == 0:
        return numeric, {
            "valid": 0,
            "invalid": invalid,
            "min": None,
            "p25": None,
            "median": None,
            "p75": None,
            "max": None,
            "mean": None,
            "std": None,
            "zeros": 0,
            "negatives": 0,
            "outliers": 0,
            "outlier_pct": None,
        }
    q1, q3 = np.percentile(finite.to_numpy(), [25, 75])
    iqr = q3 - q1
    low = q1 - 1.5 * iqr
    high = q3 + 1.5 * iqr
    outliers = int(((finite < low) | (finite > high)).sum()) if iqr > 0 else 0
    stats = {
        "valid": valid,
        "invalid": invalid,
        "min": float(finite.min()),
        "p25": float(q1),
        "median": float(finite.median()),
        "p75": float(q3),
        "max": float(finite.max()),
        "mean": float(finite.mean()),
        "std": float(finite.std(ddof=0)),
        "zeros": int((finite == 0).sum()),
        "negatives": int((finite < 0).sum()),
        "outliers": outliers,
        "outlier_pct": round(outliers / valid, 6),
    }
    return numeric, stats


def _date_stats(series: pd.Series) -> Tuple[Optional[pd.Series], Dict[str, Any]]:
    if len(series) == 0:
        return None, {"valid": 0, "invalid": 0, "min": None, "max": None, "span_days": None}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            parsed = pd.to_datetime(series, errors="coerce", format="mixed")
    except (TypeError, ValueError):
        parsed = pd.Series(pd.NaT, index=series.index)
    valid_series = parsed.dropna()
    valid = int(len(valid_series))
    invalid = int(len(series) - valid)
    if valid == 0:
        return parsed, {"valid": 0, "invalid": invalid, "min": None, "max": None, "span_days": None}
    return parsed, {
        "valid": valid,
        "invalid": invalid,
        "min": valid_series.min().strftime("%Y-%m-%d"),
        "max": valid_series.max().strftime("%Y-%m-%d"),
        "span_days": int((valid_series.max() - valid_series.min()).days),
    }


def _looks_like_dates(series: pd.Series, name: str) -> bool:
    if series.empty:
        return False
    digits = series.str.contains(r"\d", regex=True).mean()
    avg_len = series.str.len().mean()
    if digits < 0.5 or avg_len < 5:
        return False
    year_frac = series.str.contains(_YEAR_RE, regex=True).mean()
    return year_frac >= 0.3 or _DATE_NAME_RE.search(name) is not None


def _safe_examples(series: pd.Series, limit: int = 3) -> List[str]:
    values: List[str] = []
    for value in series.drop_duplicates().tolist():
        text = str(value)
        if len(text) > 120:
            text = text[:117] + "…"
        values.append(text)
        if len(values) >= limit:
            break
    return values


def profile_generic(
    df: pd.DataFrame,
    input_path: str | Path,
    *,
    encoding: Optional[str] = None,
    delimiter: Optional[str] = None,
    note: Optional[str] = None,
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a JSON-serialisable profile for an arbitrary table."""
    work = normalize_frame(df)
    missing = _missing_mask(work)
    rows, columns_count = work.shape
    cells = rows * columns_count
    missing_cells = int(missing.to_numpy().sum())
    complete_rows = int((~missing.any(axis=1)).sum()) if columns_count else rows
    rows_with_missing = rows - complete_rows
    empty_rows = int(missing.all(axis=1).sum()) if columns_count else 0
    duplicate_mask = work.duplicated(keep="first")
    duplicate_rows = int(duplicate_mask.sum())
    rows_after_dedupe = int(rows - duplicate_rows)

    column_profiles: List[Dict[str, Any]] = []
    issues: List[Dict[str, Any]] = []

    def add_issue(
        severity: str,
        title: str,
        detail: str,
        recommendation: str,
        column: Optional[str] = None,
    ) -> None:
        issues.append(
            {
                "severity": severity,
                "column": column,
                "title": title,
                "detail": detail,
                "recommendation": recommendation,
            }
        )

    if rows == 0:
        add_issue(
            "high",
            "文件没有数据行",
            "只有表头，没有任何数据记录。",
            "确认导出范围或过滤条件；若文件正常，请检查是否只导出了模板。",
        )
    if empty_rows:
        add_issue(
            "high",
            f"{empty_rows} 行整行为空",
            f"这 {empty_rows} 行的所有列都是空值或缺失标记。",
            "确认是否为导出空白行或分隔符错误；修复数据源后再分析。",
        )
    if duplicate_rows:
        pct = duplicate_rows / rows if rows else 0.0
        add_issue(
            "high" if pct >= 0.05 else "medium",
            f"{duplicate_rows} 行完全重复（{pct * 100:.1f}%）",
            "按去首尾空白后的所有列逐行比较（保留首次出现的行）。",
            "确认这些行是真实重复事件还是重复导入；通用模式不去判断业务主键。",
        )

    for name in work.columns:
        col = work[name]
        mask = missing[name]
        non_missing = col[~mask]
        n_non_missing = int(len(non_missing))
        n_missing = int(mask.sum())
        missing_pct = (n_missing / rows) if rows else 0.0
        unique_count = int(non_missing.nunique())
        unique_pct = (unique_count / n_non_missing) if n_non_missing else 0.0

        numeric_ratio = 0.0
        numeric_series: Optional[pd.Series] = None
        numeric_stats: Optional[Dict[str, Any]] = None
        numeric_invalid_series: Optional[pd.Series] = None
        date_ratio = 0.0
        date_series: Optional[pd.Series] = None
        date_stats: Optional[Dict[str, Any]] = None
        date_invalid_series: Optional[pd.Series] = None
        inferred_type = "text"

        if n_non_missing == 0:
            inferred_type = "empty"
        else:
            numeric_series, numeric_stats = _numeric_stats(non_missing)
            numeric_ratio = numeric_stats["valid"] / n_non_missing
            if numeric_ratio >= 0.8:
                inferred_type = "numeric"
                numeric_invalid_series = non_missing[numeric_series.isna()]
            elif _looks_like_dates(non_missing, name):
                date_series, date_stats = _date_stats(non_missing)
                date_ratio = date_stats["valid"] / n_non_missing
                if date_ratio >= 0.8:
                    inferred_type = "date"
                    date_invalid_series = non_missing[date_series.isna()]
                else:
                    date_series, date_stats = None, None

        top_values: List[Dict[str, Any]] = []
        if inferred_type == "text" and 0 < unique_count <= 20:
            counts = non_missing.value_counts()
            for value, count in counts.head(5).items():
                top_values.append({"value": str(value), "count": int(count)})

        flags: List[str] = []
        if n_non_missing == 0:
            flags.append("empty")
        else:
            if missing_pct >= 0.5:
                flags.append("mostly_missing")
            elif n_missing:
                flags.append("has_missing")
            if unique_count == 1:
                flags.append("constant")
            if inferred_type == "numeric" and numeric_stats and numeric_stats["invalid"]:
                flags.append("invalid_numeric")
            if inferred_type == "date" and date_stats and date_stats["invalid"]:
                flags.append("invalid_date")
            if inferred_type == "text" and n_non_missing >= 20 and unique_count == n_non_missing:
                flags.append("all_unique")
            if inferred_type == "text" and unique_count > 20 and unique_pct >= 0.9:
                flags.append("high_cardinality")

        column_info: Dict[str, Any] = {
            "name": name,
            "inferred_type": inferred_type,
            "non_missing": n_non_missing,
            "missing": n_missing,
            "missing_pct": round(missing_pct, 6),
            "unique": unique_count,
            "unique_pct": round(unique_pct, 6),
            "type_valid_pct": None,
            "top_values": top_values,
            "flags": flags,
            "stats": numeric_stats if inferred_type == "numeric" else None,
            "date": date_stats if inferred_type == "date" else None,
            "invalid_examples": [],
        }
        if inferred_type == "numeric" and numeric_stats:
            column_info["type_valid_pct"] = round(numeric_ratio, 6)
            if numeric_invalid_series is not None:
                column_info["invalid_examples"] = _safe_examples(numeric_invalid_series)
        elif inferred_type == "date" and date_stats:
            column_info["type_valid_pct"] = round(date_ratio, 6)
            if date_invalid_series is not None:
                column_info["invalid_examples"] = _safe_examples(date_invalid_series)

        if n_non_missing == 0:
            add_issue(
                "high",
                f"列「{name}」整列为空",
                f"缺失 {n_missing} / {rows} 行（100%）。",
                "确认字段是否应该存在；若字段废弃，建议在数据字典标注或删除。",
                name,
            )
        else:
            if missing_pct >= 0.5:
                add_issue(
                    "high" if missing_pct >= 0.8 else "medium",
                    f"列「{name}」缺失 {missing_pct * 100:.1f}%",
                    f"{n_missing} / {rows} 行为空或缺失标记。",
                    "确认缺失是业务含义还是采集问题；在业务定义明确前不要自动填 0。",
                    name,
                )
            elif missing_pct >= 0.2:
                add_issue(
                    "medium",
                    f"列「{name}」缺失 {missing_pct * 100:.1f}%",
                    f"{n_missing} / {rows} 行为空或缺失标记。",
                    "确认缺失是否随机；若会影响指标计算，建议在报告或看板中标注口径。",
                    name,
                )
            if unique_count == 1:
                add_issue(
                    "medium",
                    f"列「{name}」只有一个非空取值",
                    f"在 {n_non_missing} 个非空值中只有 1 个不同取值。",
                    "确认字段是否已失效；常量列对分析和区分维度贡献很低。",
                    name,
                )
            if inferred_type == "numeric" and numeric_stats and numeric_stats["invalid"]:
                examples = "、".join(column_info["invalid_examples"])
                add_issue(
                    "medium",
                    f"列「{name}」有 {numeric_stats['invalid']} 个非数值内容",
                    f"非数值示例：{examples or '（略）'}。",
                    "确认单位、货币、千分位等口径；不要直接把这些行按 0 计入统计。",
                    name,
                )
            if inferred_type == "date" and date_stats and date_stats["invalid"]:
                examples = "、".join(column_info["invalid_examples"])
                add_issue(
                    "medium",
                    f"列「{name}」有 {date_stats['invalid']} 个无法解析的日期",
                    f"示例：{examples or '（略）'}。",
                    "统一日期格式、时区和导出边界；跨地区数据要确认日月顺序。",
                    name,
                )
            if "all_unique" in flags or "high_cardinality" in flags:
                add_issue(
                    "info",
                    f"列「{name}」取值几乎每行不同",
                    f"{unique_count} / {n_non_missing} 个非空值不同。",
                    "可能是 ID 或自由文本；不要直接拿来做分组维度或饼图。",
                    name,
                )

        column_profiles.append(column_info)

    type_counts = {
        kind: sum(1 for col in column_profiles if col["inferred_type"] == kind)
        for kind in ("numeric", "date", "text", "empty")
    }
    validity_parts = [
        float(col["type_valid_pct"])
        for col in column_profiles
        if col["inferred_type"] in ("numeric", "date") and col["type_valid_pct"] is not None
    ]
    validity = (sum(validity_parts) / len(validity_parts)) if validity_parts else None
    completeness = (1 - missing_cells / cells) if cells else 0.0
    uniqueness = (1 - duplicate_rows / rows) if rows else 0.0
    if rows == 0:
        score = 0.0
    elif validity is None:
        score = 100.0 * (0.7 * completeness + 0.3 * uniqueness)
    else:
        score = 100.0 * (0.5 * completeness + 0.2 * uniqueness + 0.3 * validity)

    issues.sort(key=lambda item: _SEVERITY_RANK.get(item["severity"], 9))
    severity_counts = {
        level: sum(1 for item in issues if item["severity"] == level)
        for level in ("high", "medium", "low", "info")
    }

    input_path = Path(input_path)
    return {
        "meta": {
            "version": VERSION,
            "generated_at": generated_at or _iso_now(),
            "mode": "generic",
        },
        "dataset": {
            "name": input_path.name,
            "path": str(input_path),
            "note": note or "通用 CSV 体检：未预设业务 schema；类型推断为启发式。",
            "encoding": encoding,
            "delimiter": delimiter,
        },
        "summary": {
            "rows": rows,
            "columns": columns_count,
            "cells": cells,
            "missing_cells": missing_cells,
            "missing_pct": round((missing_cells / cells) if cells else 0.0, 6),
            "complete_rows": complete_rows,
            "rows_with_missing": rows_with_missing,
            "empty_rows": empty_rows,
            "duplicate_rows": duplicate_rows,
            "duplicate_pct": round((duplicate_rows / rows) if rows else 0.0, 6),
            "rows_after_dedupe": rows_after_dedupe,
            "memory_mb": round(float(work.memory_usage(deep=True).sum()) / 1e6, 3),
            "type_counts": type_counts,
            "validity": None if validity is None else round(validity, 6),
            "completeness": round(completeness, 6),
            "uniqueness": round(uniqueness, 6),
            "hygiene_score": round(score, 1),
            "issue_counts": severity_counts,
        },
        "columns": column_profiles,
        "issues": issues,
    }


def clean_generic_frame(df: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Safe generic clean: trim whitespace and drop exact duplicate rows.

    Deliberately no type conversion, no fill values and no business dedupe.
    """
    work = normalize_frame(df)
    before = int(len(work))
    cleaned = work.drop_duplicates(keep="first").reset_index(drop=True)
    log = {
        "rows_in": before,
        "rows_out": int(len(cleaned)),
        "exact_duplicates_removed": before - int(len(cleaned)),
        "operations": ["strip surrounding whitespace", "drop exact duplicate rows"],
        "did_not_do": ["no numeric/date coercion", "no null filling", "no business-key dedupe"],
    }
    return cleaned, log
