"""Deterministic cleaning, validation and quarantine for shipment records.

Design principle: every decision here is explainable and reproducible. The LLM
never parses dates, removes duplicates or chooses which rows to discard; it only
explains the resulting aggregates in natural language.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

from .reference import (
    COUNTRY_ALIASES,
    DATE_COLUMNS,
    MISSING_TOKENS,
    NUMERIC_COLUMNS,
    PRIORITY_ALIASES,
    RAW_COLUMNS,
    REQUIRED_COLUMNS,
    STATUS_ALIASES,
    VENDOR_ALIASES,
    VENDOR_BY_ID,
    alias_key,
)

DATE_FORMATS = [
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d %b %Y",
    "%b %d, %Y",
    "%Y/%m/%d",
    "%d-%m-%Y",
]

MISSING_LIST = sorted(MISSING_TOKENS)


# ---------------------------------------------------------------------------
# Primitive parsers — individually unit-testable functions
# ---------------------------------------------------------------------------
def is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, (float, np.floating)) and np.isnan(value):
        return True
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return pd.isna(value)
    return str(value).strip().casefold() in MISSING_TOKENS


def clean_text(value: Any) -> str:
    if is_missing(value):
        return ""
    return re.sub(r"\s+", " ", str(value).strip())


def normalize_id(value: Any) -> str:
    if is_missing(value):
        return ""
    return re.sub(r"\s+", "", str(value).strip()).upper()


def canonicalize_status(value: Any) -> Optional[str]:
    key = alias_key(value)
    return STATUS_ALIASES.get(key) if key else None


def canonicalize_country(value: Any) -> Optional[str]:
    key = alias_key(value)
    return COUNTRY_ALIASES.get(key) if key else None


def canonicalize_vendor_name(value: Any) -> Optional[str]:
    key = alias_key(value)
    return VENDOR_ALIASES.get(key) if key else None


def canonicalize_priority(value: Any) -> Optional[str]:
    key = alias_key(value)
    return PRIORITY_ALIASES.get(key) if key else None


def parse_mixed_date(value: Any) -> pd.Timestamp:
    """Parse one of the messy date forms; return NaT when it cannot be parsed."""
    if is_missing(value):
        return pd.NaT
    if isinstance(value, pd.Timestamp):
        return value
    if isinstance(value, datetime):
        return pd.Timestamp(value.date())
    if isinstance(value, date):
        return pd.Timestamp(value)
    text = " ".join(str(value).strip().split())
    for fmt in DATE_FORMATS:
        try:
            return pd.Timestamp(datetime.strptime(text, fmt))
        except ValueError:
            continue
    return pd.NaT


def parse_mixed_dates(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series.map(parse_mixed_date), errors="coerce")


def _parse_one_number(value: Any) -> float:
    if is_missing(value):
        return np.nan
    if isinstance(value, (int, float, np.integer, np.floating)):
        return float(value)
    text = str(value).strip().replace("−", "-")
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    # Strip currency symbols, units and thousands separators.
    text = text.replace(",", "")
    text = re.sub(r"[A-Za-z$£€¥\s]", "", text)
    if text.endswith("%"):
        text = text[:-1]
    try:
        number = float(text)
    except ValueError:
        return np.nan
    return -number if negative else number


def parse_numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series.map(_parse_one_number), errors="coerce")


# ---------------------------------------------------------------------------
# Result object
# ---------------------------------------------------------------------------
@dataclass
class CleaningResult:
    clean: pd.DataFrame
    quarantine: pd.DataFrame
    log: Dict[str, Any]


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------
def _missing(series: pd.Series) -> pd.Series:
    return series.map(is_missing)


def _row_reasons(row: pd.Series) -> List[str]:
    reasons: List[str] = []

    # Missing required fields
    for col in REQUIRED_COLUMNS:
        value = row.get(col)
        if col in DATE_COLUMNS or col in NUMERIC_COLUMNS:
            if pd.isna(value):
                reasons.append(f"missing_required:{col}")
        elif is_missing(value):
            reasons.append(f"missing_required:{col}")

    # Unparseable dates and numeric fields
    for col in DATE_COLUMNS:
        if row.get(f"_bad_date_{col}", False):
            reasons.append(f"invalid_date:{col}")
    for col in NUMERIC_COLUMNS:
        if row.get(f"_bad_num_{col}", False):
            reasons.append(f"invalid_numeric:{col}")

    # Numeric domains
    qty = row.get("quantity", np.nan)
    weight = row.get("weight_kg", np.nan)
    cost = row.get("cost_usd", np.nan)
    if pd.notna(qty) and qty <= 0:
        reasons.append("nonpositive:quantity")
    if pd.notna(weight) and weight <= 0:
        reasons.append("nonpositive:weight_kg")
    if pd.notna(cost) and cost < 0:
        reasons.append("negative:cost_usd")

    # Reference data
    if row.get("_unknown_status", False):
        reasons.append("unknown_status")
    if row.get("_unknown_origin", False):
        reasons.append("unknown_country:origin_country")
    if row.get("_unknown_destination", False):
        reasons.append("unknown_country:destination_country")
    if row.get("_unknown_vendor", False):
        reasons.append("unknown_vendor")

    # Date ordering
    order = row.get("order_date", pd.NaT)
    promised = row.get("promised_date", pd.NaT)
    ship = row.get("ship_date", pd.NaT)
    delivery = row.get("delivery_date", pd.NaT)
    if pd.notna(order) and pd.notna(promised) and promised < order:
        reasons.append("date_order:promised_before_order")
    if pd.notna(order) and pd.notna(ship) and ship < order:
        reasons.append("date_order:ship_before_order")
    if pd.notna(ship) and pd.notna(delivery) and delivery < ship:
        reasons.append("date_order:delivery_before_ship")

    # Status / delivery-date consistency
    status = row.get("status", "")
    if status == "Delivered" and pd.isna(delivery):
        reasons.append("delivered_missing_delivery_date")
    if status in ("In Transit", "Cancelled", "Exception") and pd.notna(delivery):
        reasons.append("non_delivered_with_delivery_date")

    return reasons


def clean_shipments(df: pd.DataFrame) -> CleaningResult:
    if df is None:
        raise ValueError("Input dataframe is None")

    work = df.copy()
    work.columns = [str(c).strip() for c in work.columns]

    # Make sure every expected column exists so the rules can run unchanged.
    for col in RAW_COLUMNS:
        if col not in work.columns:
            work[col] = ""

    log: Dict[str, Any] = {
        "rows_in": int(len(work)),
        "columns_in": int(len(df.columns)),
        "field_fixes": {
            "shipment_id_normalized": 0,
            "booking_id_normalized": 0,
            "status_canonicalized": 0,
            "vendor_name_canonicalized": 0,
            "origin_country_canonicalized": 0,
            "destination_country_canonicalized": 0,
            "priority_canonicalized": 0,
            "on_time_flag_recomputed": 0,
        },
        "exact_duplicates_removed": 0,
        "conflicting_duplicate_groups": 0,
        "conflicting_duplicate_rows_removed": 0,
        "quarantined": 0,
        "rule_failures": {},
    }

    # ---------- Trim text ----------
    for col in RAW_COLUMNS:
        work[col] = work[col].map(clean_text)

    # ---------- Canonical identifiers ----------
    raw_shipment_ids = work["shipment_id"].copy()
    raw_booking_ids = work["booking_id"].copy()
    work["shipment_id"] = work["shipment_id"].map(normalize_id)
    work["booking_id"] = work["booking_id"].map(normalize_id)
    work["customer_id"] = work["customer_id"].map(normalize_id)
    work["vendor_id"] = work["vendor_id"].map(normalize_id)
    log["field_fixes"]["shipment_id_normalized"] = int((raw_shipment_ids != work["shipment_id"]).sum())
    log["field_fixes"]["booking_id_normalized"] = int((raw_booking_ids != work["booking_id"]).sum())

    # ---------- Canonical categorical values ----------
    raw_status = work["status"].copy()
    canon_status = work["status"].map(canonicalize_status)
    work["_unknown_status"] = canon_status.isna()
    work["status"] = canon_status.fillna(raw_status)

    raw_origin = work["origin_country"].copy()
    canon_origin = work["origin_country"].map(canonicalize_country)
    work["_unknown_origin"] = canon_origin.isna()
    work["origin_country"] = canon_origin.fillna(raw_origin)

    raw_destination = work["destination_country"].copy()
    canon_destination = work["destination_country"].map(canonicalize_country)
    work["_unknown_destination"] = canon_destination.isna()
    work["destination_country"] = canon_destination.fillna(raw_destination)

    raw_vendor = work["vendor_name"].copy()
    canon_vendor = work["vendor_name"].map(canonicalize_vendor_name)
    # Recover vendor_name from the governed vendor_id when the name is malformed.
    from_id = work["vendor_id"].map(VENDOR_BY_ID)
    work["vendor_name"] = canon_vendor.fillna(from_id).fillna(raw_vendor)

    priority_raw = work["priority"].copy()
    priority_canon = work["priority"].map(canonicalize_priority)
    work["priority"] = priority_canon.fillna(priority_raw)

    log["field_fixes"]["status_canonicalized"] = int((raw_status != work["status"]).sum())
    log["field_fixes"]["origin_country_canonicalized"] = int((raw_origin != work["origin_country"]).sum())
    log["field_fixes"]["destination_country_canonicalized"] = int((raw_destination != work["destination_country"]).sum())
    log["field_fixes"]["vendor_name_canonicalized"] = int((raw_vendor != work["vendor_name"]).sum())
    log["field_fixes"]["priority_canonicalized"] = int((priority_raw != work["priority"]).sum())

    # Vendor is known if the ID is in the governed map OR the name maps to a known canonical vendor.
    known_vendor_ids = set(VENDOR_BY_ID.keys())
    work["_unknown_vendor"] = ~(
        work["vendor_id"].isin(known_vendor_ids)
        | work["vendor_name"].isin(VENDOR_BY_ID.values())
    )

    # ---------- Dates ----------
    for col in DATE_COLUMNS:
        raw = work[col].copy()
        parsed = parse_mixed_dates(raw)
        work[f"_bad_date_{col}"] = raw.ne("") & parsed.isna()
        work[col] = parsed

    # ---------- Numbers ----------
    for col in NUMERIC_COLUMNS:
        raw = work[col].copy()
        parsed = parse_numeric(raw)
        work[f"_bad_num_{col}"] = raw.ne("") & parsed.isna()
        work[col] = parsed

    # ---------- On-time flag (computed, never trusted blindly) ----------
    raw_flag = work["on_time_flag"].str.upper()
    actual_flag = pd.Series("", index=work.index, dtype="object")
    delivered_mask = work["status"].eq("Delivered")
    valid_delivery = delivered_mask & work["delivery_date"].notna() & work["promised_date"].notna()
    actual_flag.loc[valid_delivery] = np.where(
        work.loc[valid_delivery, "delivery_date"] <= work.loc[valid_delivery, "promised_date"],
        "Y",
        "N",
    )
    # Count explicitly wrong flags before overwriting. A blank flag is treated
    # as "not asserted" (it can be derived); a wrong Y/N is a data conflict.
    wrong_flag = valid_delivery & raw_flag.isin(["Y", "N"]) & raw_flag.ne(actual_flag)
    log["field_fixes"]["on_time_flag_recomputed"] = int(wrong_flag.sum())
    work["on_time_flag"] = actual_flag

    # ---------- Duplicate handling ----------
    normalized_cols = [c for c in RAW_COLUMNS if c in work.columns]
    before = len(work)
    work = work.drop_duplicates(subset=normalized_cols, keep="first")
    log["exact_duplicates_removed"] = int(before - len(work))

    # Completeness proxy used to choose a survivor when duplicate IDs disagree.
    complete_count = pd.Series(0, index=work.index, dtype="int64")
    for col in REQUIRED_COLUMNS:
        if col in DATE_COLUMNS or col in NUMERIC_COLUMNS:
            complete_count += work[col].notna().astype("int64")
        else:
            complete_count += work[col].map(lambda v: not is_missing(v)).astype("int64")
    work["_complete_count"] = complete_count
    work["_original_order"] = np.arange(len(work))

    keep_index: List[int] = []
    for shipment_id, group in work.loc[work["shipment_id"].ne("")].groupby("shipment_id", sort=False):
        if len(group) > 1:
            log["conflicting_duplicate_groups"] += 1
            log["conflicting_duplicate_rows_removed"] += int(len(group) - 1)
            survivor = (
                group.sort_values(["_complete_count", "_original_order"], ascending=[False, True]).index[0]
            )
            keep_index.append(survivor)
        else:
            keep_index.append(group.index[0])
    # Rows without a shipment_id cannot be grouped; keep all for quarantine.
    keep_index.extend(work.loc[work["shipment_id"].eq("")].index.tolist())
    work = work.loc[work.index.isin(keep_index)].sort_values("_original_order").reset_index(drop=True)

    # ---------- Rule evaluation / quarantine ----------
    reason_lists = work.apply(_row_reasons, axis=1)
    work["quarantine_reasons"] = reason_lists.map(lambda xs: ";".join(xs))

    rule_failures: Dict[str, int] = {}
    for reasons in reason_lists:
        for reason in reasons:
            rule_failures[reason] = rule_failures.get(reason, 0) + 1
    log["rule_failures"] = dict(sorted(rule_failures.items(), key=lambda kv: (-kv[1], kv[0])))

    quarantined = work.loc[work["quarantine_reasons"].ne("")].copy()
    clean = work.loc[work["quarantine_reasons"].eq("")].copy()
    clean = clean.drop(columns=[c for c in clean.columns if c.startswith("_")], errors="ignore")
    quarantined = quarantined.drop(columns=[c for c in quarantined.columns if c.startswith("_")], errors="ignore")

    # ---------- Derived columns for the analysis-ready table ----------
    clean["delay_days"] = np.where(
        clean["status"].eq("Delivered") & clean["delivery_date"].notna() & clean["promised_date"].notna(),
        (clean["delivery_date"] - clean["promised_date"]).dt.days,
        np.nan,
    )
    clean["lead_time_days"] = np.where(
        clean["status"].eq("Delivered") & clean["delivery_date"].notna() & clean["ship_date"].notna(),
        (clean["delivery_date"] - clean["ship_date"]).dt.days,
        np.nan,
    )
    clean["order_month"] = clean["order_date"].dt.strftime("%Y-%m")

    # Keep a tidy column order for both files.
    ordered = (
        [c for c in RAW_COLUMNS if c in clean.columns]
        + [c for c in ("delay_days", "lead_time_days", "order_month") if c in clean.columns]
    )
    clean = clean.loc[:, ordered]
    quarantine_cols = [c for c in RAW_COLUMNS if c in quarantined.columns] + ["quarantine_reasons"]
    quarantined = quarantined.loc[:, quarantine_cols]

    log["quarantined"] = int(len(quarantined))
    log["rows_out"] = int(len(clean))
    log["rows_after_dedupe"] = int(len(work))
    log["rule_failures_total_rows"] = int(len(quarantined))

    return CleaningResult(clean=clean.reset_index(drop=True), quarantine=quarantined.reset_index(drop=True), log=log)
