"""Transparent data-quality scoring for raw and cleaned shipment tables."""
from __future__ import annotations

from typing import Any, Dict

import numpy as np
import pandas as pd

from .cleaning import (
    canonicalize_country,
    canonicalize_status,
    canonicalize_vendor_name,
    clean_text,
    is_missing,
    normalize_id,
    parse_mixed_dates,
    parse_numeric,
)
from .reference import (
    DATE_COLUMNS,
    NUMERIC_COLUMNS,
    REQUIRED_COLUMNS,
    VENDOR_BY_ID,
)

WEIGHTS = {
    "completeness": 0.35,
    "validity": 0.25,
    "uniqueness": 0.20,
    "consistency": 0.20,
}


def _date_col(series: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(series):
        return pd.to_datetime(series, errors="coerce")
    return parse_mixed_dates(series)


def _num_col(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")
    return parse_numeric(series)


def assess_quality(df: pd.DataFrame, stage: str = "unknown") -> Dict[str, Any]:
    """Return component scores, weighted score and rule counts.

    Definitions used in the demo (documented in README):
    - completeness: non-missing required cells / all required cells
    - validity: rows whose present values pass parse/domain/reference checks
    - uniqueness: distinct non-empty shipment IDs / rows
    - consistency: rows where dates are ordered correctly and status matches
      the delivery date; an explicitly wrong on_time_flag is also inconsistent
    """
    frame = df.copy()
    n = len(frame)
    if n == 0:
        return {
            "stage": stage,
            "rows": 0,
            "columns": len(REQUIRED_COLUMNS),
            "weights": WEIGHTS,
            "completeness": 1.0,
            "validity": 1.0,
            "uniqueness": 1.0,
            "consistency": 1.0,
            "overall": 100.0,
            "missing_by_column": {c: 0 for c in REQUIRED_COLUMNS},
            "rule_failures": {},
            "missing_cells": 0,
        }

    for col in REQUIRED_COLUMNS + ["delivery_date", "on_time_flag"]:
        if col not in frame.columns:
            frame[col] = ""

    ids = frame["shipment_id"].map(normalize_id)
    unique_ids = int(ids[ids.ne("")].nunique())
    uniqueness = float(unique_ids / n)

    # ---- Missing-by-column ----
    missing = pd.DataFrame(index=frame.index)
    dates: Dict[str, pd.Series] = {}
    nums: Dict[str, pd.Series] = {}

    for col in REQUIRED_COLUMNS:
        if col in DATE_COLUMNS:
            parsed = _date_col(frame[col])
            dates[col] = parsed
            missing[col] = parsed.isna() & frame[col].map(is_missing)
        elif col in NUMERIC_COLUMNS:
            parsed = _num_col(frame[col])
            nums[col] = parsed
            missing[col] = parsed.isna() & frame[col].map(is_missing)
        else:
            missing[col] = frame[col].map(is_missing)

    missing_by_column = {c: int(missing[c].sum()) for c in REQUIRED_COLUMNS}
    missing_cells = int(missing.to_numpy().sum())
    completeness = float(1.0 - missing_cells / (n * len(REQUIRED_COLUMNS)))

    # Delivery date is needed for the consistency checks even though it is not
    # in REQUIRED_COLUMNS (it is conditional on status = Delivered).
    delivery = _date_col(frame["delivery_date"])
    dates["delivery_date"] = delivery

    # ---- Validity: parse/domain/reference on present values ----
    invalid_cells = pd.DataFrame(False, index=frame.index, columns=REQUIRED_COLUMNS)

    for col in DATE_COLUMNS:
        if col in dates:
            invalid_cells[col] = frame[col].map(lambda v: not is_missing(v)) & dates[col].isna()
    for col in NUMERIC_COLUMNS:
        present = ~frame[col].map(is_missing)
        invalid_cells[col] = present & (nums[col].isna())
    invalid_cells["quantity"] |= nums["quantity"].notna() & (nums["quantity"] <= 0)
    invalid_cells["weight_kg"] |= nums["weight_kg"].notna() & (nums["weight_kg"] <= 0)
    invalid_cells["cost_usd"] |= nums["cost_usd"].notna() & (nums["cost_usd"] < 0)

    status_canon = frame["status"].map(canonicalize_status)
    invalid_cells["status"] = frame["status"].map(lambda v: not is_missing(v)) & status_canon.isna()

    origin_canon = frame["origin_country"].map(canonicalize_country)
    destination_canon = frame["destination_country"].map(canonicalize_country)
    invalid_cells["origin_country"] = frame["origin_country"].map(lambda v: not is_missing(v)) & origin_canon.isna()
    invalid_cells["destination_country"] = frame["destination_country"].map(
        lambda v: not is_missing(v)
    ) & destination_canon.isna()

    vendor_ok = frame["vendor_id"].isin(VENDOR_BY_ID) | frame["vendor_name"].map(
        canonicalize_vendor_name
    ).notna()
    invalid_cells["vendor_id"] = frame["vendor_id"].map(lambda v: not is_missing(v)) & ~vendor_ok
    invalid_cells["vendor_name"] = frame["vendor_name"].map(lambda v: not is_missing(v)) & ~vendor_ok

    valid_rows = ~invalid_cells.any(axis=1)
    validity = float(valid_rows.mean())

    # ---- Consistency: date order, status/date agreement, on_time_flag ----
    order = dates.get("order_date", pd.Series(pd.NaT, index=frame.index))
    promised = dates.get("promised_date", pd.Series(pd.NaT, index=frame.index))
    ship = dates.get("ship_date", pd.Series(pd.NaT, index=frame.index))

    date_order_ok = pd.Series(True, index=frame.index)
    date_order_ok &= order.notna() & promised.notna() & ship.notna()
    date_order_ok &= promised >= order
    date_order_ok &= ship >= order

    known_status = status_canon.notna()
    delivered_mask = status_canon.eq("Delivered")
    non_delivered_mask = status_canon.isin(["In Transit", "Cancelled", "Exception"])

    status_date_ok = pd.Series(True, index=frame.index)
    status_date_ok &= ~(delivered_mask & delivery.isna())
    status_date_ok &= ~(non_delivered_mask & delivery.notna())
    status_date_ok &= ~(delivered_mask & delivery.notna() & ship.notna() & (delivery < ship))

    # An explicitly stated on_time_flag that contradicts the dates is a
    # consistency defect. A blank flag is allowed because it is derivable.
    raw_flag = frame["on_time_flag"].map(clean_text).str.upper()
    computed_flag = pd.Series("", index=frame.index, dtype="object")
    has_dates = delivered_mask & delivery.notna() & promised.notna()
    computed_flag.loc[has_dates] = np.where(
        delivery.loc[has_dates] <= promised.loc[has_dates], "Y", "N"
    )
    flag_mismatch = has_dates & raw_flag.isin(["Y", "N"]) & raw_flag.ne(computed_flag)

    consistency_ok = known_status & date_order_ok & status_date_ok & ~flag_mismatch
    consistency = float(consistency_ok.mean())

    # ---- Rule failure counts (rows, not cells) ----
    any_invalid_date = pd.Series(False, index=frame.index)
    for col in DATE_COLUMNS:
        if col in dates:
            any_invalid_date |= frame[col].map(lambda v: not is_missing(v)) & dates[col].isna()
    any_invalid_numeric = pd.Series(False, index=frame.index)
    for col in NUMERIC_COLUMNS:
        any_invalid_numeric |= invalid_cells[col]
    domain_violation = (
        invalid_cells["quantity"] | invalid_cells["weight_kg"] | invalid_cells["cost_usd"]
    ) & ~any_invalid_numeric
    duplicate_mask = ids.ne("") & ids.duplicated(keep=False)
    missing_any_required = missing.any(axis=1)
    vendor_present = ~frame["vendor_id"].map(is_missing) | ~frame["vendor_name"].map(is_missing)
    known_three_dates = order.notna() & promised.notna() & ship.notna()

    rule_failures = {
        "missing_required_rows": int(missing_any_required.sum()),
        "invalid_date_rows": int(any_invalid_date.sum()),
        "invalid_numeric_rows": int(any_invalid_numeric.sum()),
        "domain_violation_rows": int(domain_violation.sum()),
        "unknown_status_rows": int((frame["status"].map(lambda v: not is_missing(v)) & status_canon.isna()).sum()),
        "unknown_country_rows": int(
            (frame["origin_country"].map(lambda v: not is_missing(v)) & origin_canon.isna()).sum()
            + (frame["destination_country"].map(lambda v: not is_missing(v)) & destination_canon.isna()).sum()
        ),
        "unknown_vendor_rows": int((vendor_present & ~vendor_ok).sum()),
        "date_order_violation_rows": int((known_three_dates & ~date_order_ok).sum()),
        "status_date_violation_rows": int((known_status & ~status_date_ok).sum()),
        "on_time_flag_mismatch_rows": int(flag_mismatch.sum()),
        "duplicate_shipment_id_rows": int(duplicate_mask.sum()),
    }

    overall = 100.0 * (
        WEIGHTS["completeness"] * completeness
        + WEIGHTS["validity"] * validity
        + WEIGHTS["uniqueness"] * uniqueness
        + WEIGHTS["consistency"] * consistency
    )

    return {
        "stage": stage,
        "rows": int(n),
        "columns": len(REQUIRED_COLUMNS),
        "weights": WEIGHTS,
        "completeness": round(completeness, 6),
        "validity": round(validity, 6),
        "uniqueness": round(uniqueness, 6),
        "consistency": round(consistency, 6),
        "overall": round(float(overall), 2),
        "missing_by_column": missing_by_column,
        "rule_failures": rule_failures,
        "missing_cells": int(missing_cells),
    }
