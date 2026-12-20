"""Partial-schema shipment analysis.

The governed rule pack assumes all 18 RAW_COLUMNS.  Real exports often contain
only some of them.  This module runs the same deterministic parsers and
checks on *whichever governed fields are available*, quarantines rows only when
a rule can actually be evaluated, and labels any business indicator whose
inputs are missing instead of inventing a value.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Sequence

import numpy as np
import pandas as pd

from .cleaning import (
    canonicalize_country,
    canonicalize_priority,
    canonicalize_status,
    canonicalize_vendor_name,
    clean_text,
    is_missing,
    normalize_id,
    parse_mixed_dates,
    parse_numeric,
)
from .mapping import CORE_FIELDS, PARTIAL_MIN_FIELDS
from .reference import (
    DATE_COLUMNS,
    NUMERIC_COLUMNS,
    RAW_COLUMNS,
    REQUIRED_COLUMNS,
    VENDOR_BY_ID,
)

PARTIAL_WEIGHTS = {
    "completeness": 0.35,
    "validity": 0.25,
    "uniqueness": 0.20,
    "consistency": 0.20,
}


@dataclass
class PartialResult:
    clean: pd.DataFrame
    quarantine: pd.DataFrame
    quality: Dict[str, Any]
    business: Dict[str, Any]
    log: Dict[str, Any]
    available_fields: List[str]
    missing_fields: List[str]


# ---------------------------------------------------------------------------
# Parsing helpers that accept both raw strings and already-cleaned values
# ---------------------------------------------------------------------------
def _date_col(series: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(series):
        return pd.to_datetime(series, errors="coerce")
    return parse_mixed_dates(series)


def _num_col(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")
    return parse_numeric(series)


def _column(frame: pd.DataFrame, name: str) -> pd.Series:
    if name in frame.columns:
        return frame[name]
    return pd.Series("", index=frame.index, dtype="object")


def _canonical_status_series(frame: pd.DataFrame) -> pd.Series:
    return _column(frame, "status").map(canonicalize_status)


def _vendor_ok(frame: pd.DataFrame) -> pd.Series:
    ids = _column(frame, "vendor_id").map(normalize_id)
    names = _column(frame, "vendor_name").map(canonicalize_vendor_name)
    return ids.isin(VENDOR_BY_ID) | names.notna()


def assess_partial_quality(
    frame: pd.DataFrame,
    available_fields: Sequence[str] | None = None,
    stage: str = "unknown",
) -> Dict[str, Any]:
    """Score only the dimensions that can be computed from present fields."""
    work = frame.copy()
    available = (
        [col for col in RAW_COLUMNS if col in work.columns]
        if available_fields is None
        else [col for col in RAW_COLUMNS if col in work.columns and col in set(available_fields)]
    )
    n = len(work)
    required_present = [col for col in REQUIRED_COLUMNS if col in available]
    base: Dict[str, Any] = {
        "stage": stage,
        "rows": int(n),
        "columns": len(available),
        "available_fields": list(available),
        "required_fields_present": required_present,
        "weights": PARTIAL_WEIGHTS,
    }
    if n == 0:
        base.update(
            {
                "completeness": 1.0,
                "validity": 1.0,
                "uniqueness": 1.0,
                "consistency": None,
                "overall": 100.0,
                "missing_by_column": {c: 0 for c in available},
                "missing_cells": 0,
                "rule_failures": {},
                "weights_used": {},
                "basis": {},
                "components_unavailable": ["consistency"],
            }
        )
        return base

    # ---- Missing cells (only missing, not invalid) ----
    missing = pd.DataFrame(False, index=work.index, columns=available)
    dates: Dict[str, pd.Series] = {}
    nums: Dict[str, pd.Series] = {}
    for col in available:
        if col in DATE_COLUMNS:
            parsed = _date_col(work[col])
            dates[col] = parsed
            if pd.api.types.is_datetime64_any_dtype(work[col]):
                missing[col] = work[col].isna()
            else:
                missing[col] = work[col].map(is_missing)
        elif col in NUMERIC_COLUMNS:
            parsed = _num_col(work[col])
            nums[col] = parsed
            if pd.api.types.is_numeric_dtype(work[col]):
                missing[col] = work[col].isna()
            else:
                missing[col] = work[col].map(is_missing)
        else:
            missing[col] = work[col].map(is_missing)
    missing_by_column = {col: int(missing[col].sum()) for col in available}
    missing_cells = int(missing.to_numpy().sum())
    completeness = float(1.0 - missing_cells / (n * len(available))) if available else 1.0

    # ---- Validity on present values only ----
    invalid = pd.DataFrame(False, index=work.index, columns=available)
    status_canon = _canonical_status_series(work)
    for col in available:
        if col in DATE_COLUMNS:
            non_missing = ~work[col].map(is_missing)
            invalid[col] = non_missing & dates[col].isna()
        elif col in NUMERIC_COLUMNS:
            non_missing = ~work[col].map(is_missing)
            invalid[col] = non_missing & nums[col].isna()
        elif col == "status":
            non_missing = ~work[col].map(is_missing)
            invalid[col] = non_missing & status_canon.isna()
        elif col in ("origin_country", "destination_country"):
            non_missing = ~work[col].map(is_missing)
            invalid[col] = non_missing & work[col].map(canonicalize_country).isna()
        elif col in ("vendor_id", "vendor_name"):
            non_missing = ~work[col].map(is_missing)
            invalid[col] = non_missing & ~_vendor_ok(work)
    if "quantity" in available:
        invalid["quantity"] |= nums["quantity"].notna() & (nums["quantity"] <= 0)
    if "weight_kg" in available:
        invalid["weight_kg"] |= nums["weight_kg"].notna() & (nums["weight_kg"] <= 0)
    if "cost_usd" in available:
        invalid["cost_usd"] |= nums["cost_usd"].notna() & (nums["cost_usd"] < 0)

    valid_rows = ~invalid.any(axis=1)
    validity = float(valid_rows.mean()) if available else 1.0

    # ---- Uniqueness: ID ratio when IDs exist, else duplicate-row ratio ----
    if "shipment_id" in available:
        ids = work["shipment_id"].map(normalize_id)
        unique_ids = int(ids[ids.ne("")].nunique())
        uniqueness = float(unique_ids / n)
        uniqueness_basis = "distinct shipment_id / rows"
    else:
        duplicate_rows = int(work.duplicated(subset=available, keep="first").sum())
        uniqueness = float(1.0 - duplicate_rows / n)
        uniqueness_basis = "unique present-field rows / rows"

    # ---- Consistency: only checks whose input fields are present ----
    consistency_checks: List[str] = []
    date_order_ok = pd.Series(True, index=work.index)
    for left, right, label in (
        ("order_date", "promised_date", "promised_before_order"),
        ("order_date", "ship_date", "ship_before_order"),
        ("ship_date", "delivery_date", "delivery_before_ship"),
    ):
        if left in dates and right in dates:
            both = dates[left].notna() & dates[right].notna()
            bad = both & (dates[right] < dates[left])
            date_order_ok &= ~bad
            consistency_checks.append(label)

    status_date_ok = pd.Series(True, index=work.index)
    if "status" in available:
        known_status = status_canon.notna()
        delivered_mask = status_canon.eq("Delivered")
        non_delivered_mask = status_canon.isin(["In Transit", "Cancelled", "Exception"])
        if "delivery_date" in dates:
            delivery = dates["delivery_date"]
            status_date_ok &= ~(delivered_mask & delivery.isna())
            status_date_ok &= ~(non_delivered_mask & delivery.notna())
            consistency_checks.append("status_delivery_date_agreement")
            if "ship_date" in dates:
                ship = dates["ship_date"]
                status_date_ok &= ~(delivered_mask & delivery.notna() & ship.notna() & (delivery < ship))
                consistency_checks.append("delivered_after_ship")

    flag_mismatch = pd.Series(False, index=work.index)
    has_flag_check = all(
        col in available
        for col in ("status", "delivery_date", "promised_date", "on_time_flag")
    )
    if has_flag_check:
        delivery = dates["delivery_date"]
        promised = dates["promised_date"]
        delivered_mask = status_canon.eq("Delivered")
        raw_flag = work["on_time_flag"].map(clean_text).str.upper()
        computed = pd.Series("", index=work.index, dtype="object")
        has_dates = delivered_mask & delivery.notna() & promised.notna()
        computed.loc[has_dates] = np.where(delivery.loc[has_dates] <= promised.loc[has_dates], "Y", "N")
        flag_mismatch = has_dates & raw_flag.isin(["Y", "N"]) & raw_flag.ne(computed)
        consistency_checks.append("on_time_flag_agreement")

    if consistency_checks:
        consistency: float | None = float((date_order_ok & status_date_ok & ~flag_mismatch).mean())
    else:
        consistency = None

    # ---- Rules counts ----
    present_required = [col for col in REQUIRED_COLUMNS if col in available]
    missing_present_any = missing[present_required].any(axis=1) if present_required else pd.Series(False, index=work.index)
    any_invalid_date = pd.Series(False, index=work.index)
    for col in DATE_COLUMNS:
        if col in available:
            any_invalid_date |= invalid[col]
    any_invalid_numeric = pd.Series(False, index=work.index)
    for col in NUMERIC_COLUMNS:
        if col in available:
            any_invalid_numeric |= invalid[col] & (~nums[col].isna())
    domain_violation = pd.Series(False, index=work.index)
    for col in ("quantity", "weight_kg", "cost_usd"):
        if col in available:
            domain_violation |= invalid[col] & nums[col].notna()
    unknown_status = pd.Series(False, index=work.index)
    if "status" in available:
        unknown_status = work["status"].map(lambda v: not is_missing(v)) & status_canon.isna()
    unknown_country = pd.Series(False, index=work.index)
    for col in ("origin_country", "destination_country"):
        if col in available:
            unknown_country |= work[col].map(lambda v: not is_missing(v)) & work[col].map(canonicalize_country).isna()
    vendor_present = pd.Series(False, index=work.index)
    for col in ("vendor_id", "vendor_name"):
        if col in available:
            vendor_present |= ~work[col].map(is_missing)
    unknown_vendor = vendor_present & ~_vendor_ok(work)
    date_order_violation = ~date_order_ok
    status_date_violation = pd.Series(False, index=work.index)
    if "status" in available and "delivery_date" in available:
        status_date_violation = ~status_date_ok
    duplicate_mask = pd.Series(False, index=work.index)
    if "shipment_id" in available:
        ids = work["shipment_id"].map(normalize_id)
        duplicate_mask = ids.ne("") & ids.duplicated(keep=False)
    rule_failures = {
        "missing_present_fields_rows": int(missing_present_any.sum()),
        "invalid_date_rows": int(any_invalid_date.sum()),
        "invalid_numeric_rows": int(any_invalid_numeric.sum()),
        "domain_violation_rows": int(domain_violation.sum()),
        "unknown_status_rows": int(unknown_status.sum()),
        "unknown_country_rows": int(unknown_country.sum()),
        "unknown_vendor_rows": int(unknown_vendor.sum()),
        "date_order_violation_rows": int(date_order_violation.sum()),
        "status_date_violation_rows": int(status_date_violation.sum()),
        "on_time_flag_mismatch_rows": int(flag_mismatch.sum()),
        "duplicate_shipment_id_rows": int(duplicate_mask.sum()),
    }

    components = {
        "completeness": completeness,
        "validity": validity,
        "uniqueness": uniqueness,
        "consistency": consistency,
    }
    components_unavailable = [key for key, value in components.items() if value is None]
    applicable = [key for key, value in components.items() if value is not None]
    total_weight = sum(PARTIAL_WEIGHTS[key] for key in applicable)
    weights_used = {
        key: round(PARTIAL_WEIGHTS[key] / total_weight, 6) for key in applicable
    }
    overall = 100.0 * sum(
        weights_used[key] * float(components[key]) for key in applicable
    )

    basis = {
        "completeness": f"{len(available)} 个可用字段（其中 {len(present_required)} 个属于 14 必填字段）",
        "validity": "仅统计可用字段中非空值能否通过解析/域/引用校验",
        "uniqueness": uniqueness_basis,
        "consistency": "、".join(consistency_checks) if consistency_checks else "无适用校验（未纳入总分权重）",
    }

    base.update(
        {
            "completeness": round(completeness, 6),
            "validity": round(validity, 6),
            "uniqueness": round(uniqueness, 6),
            "consistency": None if consistency is None else round(consistency, 6),
            "overall": round(float(overall), 2),
            "weights_used": weights_used,
            "basis": basis,
            "components_unavailable": components_unavailable,
            "conditionally_evaluated": bool(consistency_checks),
            "missing_by_column": missing_by_column,
            "missing_cells": int(missing_cells),
            "rule_failures": rule_failures,
        }
    )
    return base


# ---------------------------------------------------------------------------
# Cleaning pipeline
# ---------------------------------------------------------------------------
def _row_reasons(
    row: pd.Series,
    present: Sequence[str],
    *,
    dates: Dict[str, pd.Series],
    nums: Dict[str, pd.Series],
    status_canon: pd.Series,
    vendor_ok: pd.Series,
) -> List[str]:
    reasons: List[str] = []
    for col in present:
        if row.get(f"_bad_date_{col}", False):
            reasons.append(f"invalid_date:{col}")
        if row.get(f"_bad_num_{col}", False):
            reasons.append(f"invalid_numeric:{col}")
    if "quantity" in present and pd.notna(row.get("quantity", np.nan)) and row.get("quantity") <= 0:
        reasons.append("nonpositive:quantity")
    if "weight_kg" in present and pd.notna(row.get("weight_kg", np.nan)) and row.get("weight_kg") <= 0:
        reasons.append("nonpositive:weight_kg")
    if "cost_usd" in present and pd.notna(row.get("cost_usd", np.nan)) and row.get("cost_usd") < 0:
        reasons.append("negative:cost_usd")

    def _raw_non_missing(col: str) -> bool:
        return col in present and not is_missing(row.get(f"_orig_{col}", ""))

    if "status" in present and _raw_non_missing("status") and pd.isna(status_canon.loc[row.name]):
        reasons.append("unknown_status")
    if "origin_country" in present and _raw_non_missing("origin_country") and pd.isna(
        canonicalize_country(row.get("origin_country"))
    ):
        reasons.append("unknown_country:origin_country")
    if "destination_country" in present and _raw_non_missing("destination_country") and pd.isna(
        canonicalize_country(row.get("destination_country"))
    ):
        reasons.append("unknown_country:destination_country")
    if any(col in present for col in ("vendor_id", "vendor_name")) and not bool(vendor_ok.loc[row.name]):
        # Only treat it as an error when some vendor value was actually supplied.
        if any(_raw_non_missing(col) for col in ("vendor_id", "vendor_name")):
            reasons.append("unknown_vendor")

    order = dates["order_date"].loc[row.name] if "order_date" in dates else pd.NaT
    promised = dates["promised_date"].loc[row.name] if "promised_date" in dates else pd.NaT
    ship = dates["ship_date"].loc[row.name] if "ship_date" in dates else pd.NaT
    delivery = dates["delivery_date"].loc[row.name] if "delivery_date" in dates else pd.NaT
    if pd.notna(order) and pd.notna(promised) and promised < order:
        reasons.append("date_order:promised_before_order")
    if pd.notna(order) and pd.notna(ship) and ship < order:
        reasons.append("date_order:ship_before_order")
    if pd.notna(ship) and pd.notna(delivery) and delivery < ship:
        reasons.append("date_order:delivery_before_ship")

    if "status" in present:
        status = status_canon.loc[row.name]
        if status == "Delivered" and "delivery_date" in present and pd.isna(delivery):
            reasons.append("delivered_missing_delivery_date")
        if status in ("In Transit", "Cancelled", "Exception") and "delivery_date" in present and pd.notna(delivery):
            reasons.append("non_delivered_with_delivery_date")
    return reasons


def _complete_count(work: pd.DataFrame, present: Sequence[str]) -> pd.Series:
    count = pd.Series(0, index=work.index, dtype="int64")
    for col in present:
        if col in DATE_COLUMNS or col in NUMERIC_COLUMNS:
            count += work[col].notna().astype("int64")
        else:
            count += work[col].map(lambda value: not is_missing(value)).astype("int64")
    return count


def _partial_business(clean: pd.DataFrame, available: Sequence[str]) -> Dict[str, Any]:
    present = set(available)
    n = len(clean)
    requirements: Dict[str, List[str]] = {
        "total_shipments": [],
        "delivered_shipments": ["status"],
        "on_time_shipments": ["status", "delivery_date", "promised_date"],
        "on_time_rate": ["status", "delivery_date", "promised_date"],
        "late_shipments": ["status", "delivery_date", "promised_date"],
        "late_avg_delay_days": ["status", "delivery_date", "promised_date"],
        "avg_lead_time_days": ["status", "ship_date", "delivery_date"],
        "total_cost_usd": ["cost_usd"],
        "total_weight_kg": ["weight_kg"],
        "total_quantity": ["quantity"],
        "status_counts": ["status"],
        "monthly": ["status", "order_date"],
        "vendors": ["vendor_name", "status"],
        "delay_reasons": ["delay_reason", "status", "delivery_date", "promised_date"],
    }
    missing_inputs = {
        key: [col for col in cols if col not in present]
        for key, cols in requirements.items()
        if any(col not in present for col in cols)
    }
    unavailable_indicators = list(missing_inputs.keys())
    out: Dict[str, Any] = {
        "total_shipments": int(n),
        "indicator_requirements": requirements,
        "missing_inputs": missing_inputs,
        "unavailable_indicators": unavailable_indicators,
    }

    status_present = "status" in present
    delivered = clean.loc[clean["status"].eq("Delivered")].copy() if status_present else clean.iloc[0:0].copy()
    if status_present:
        out["delivered_shipments"] = int(len(delivered))
        out["status_counts"] = {
            str(key): int(value)
            for key, value in clean["status"].value_counts().sort_index().items()
        }

    has_dates = all(col in present for col in ("delivery_date", "promised_date"))
    if status_present and has_dates:
        delivery = pd.to_datetime(delivered["delivery_date"], errors="coerce")
        promised = pd.to_datetime(delivered["promised_date"], errors="coerce")
        evaluable = delivery.notna() & promised.notna()
        on_time = evaluable & (delivery <= promised)
        out["on_time_shipments"] = int(on_time.sum())
        out["on_time_rate"] = round(float(on_time.sum() / evaluable.sum()), 4) if evaluable.any() else None
        out["late_shipments"] = int((evaluable & ~on_time).sum())
        out["on_time_evaluable_shipments"] = int(evaluable.sum())
        delay = (delivery - promised).dt.days
        late = evaluable & (delay > 0)
        out["late_avg_delay_days"] = round(float(delay[late].mean()), 2) if late.any() else None
    if status_present and all(col in present for col in ("ship_date", "delivery_date")):
        ship = pd.to_datetime(delivered["ship_date"], errors="coerce")
        delivery = pd.to_datetime(delivered["delivery_date"], errors="coerce")
        lead = (delivery - ship).dt.days
        out["avg_lead_time_days"] = round(float(lead.dropna().mean()), 2) if lead.notna().any() else None

    for source, target in (("cost_usd", "total_cost_usd"), ("weight_kg", "total_weight_kg"), ("quantity", "total_quantity")):
        if source in present:
            values = pd.to_numeric(clean[source], errors="coerce").dropna()
            out[target] = round(float(values.sum()), 2) if len(values) else None

    if status_present and "order_date" in present:
        monthly_records = []
        dated = delivered.copy()
        dated["_month"] = pd.to_datetime(dated["order_date"], errors="coerce").dt.strftime("%Y-%m")
        for month, group in dated.dropna(subset=["_month"]).groupby("_month", sort=True):
            record: Dict[str, Any] = {
                "month": str(month),
                "delivered": int(len(group)),
                "on_time_rate": None,
                "avg_lead_time_days": None,
            }
            if has_dates:
                delivery = pd.to_datetime(group["delivery_date"], errors="coerce")
                promised = pd.to_datetime(group["promised_date"], errors="coerce")
                evaluable = delivery.notna() & promised.notna()
                if evaluable.any():
                    record["on_time_rate"] = round(float((evaluable & (delivery <= promised)).sum() / evaluable.sum()), 4)
            if all(col in present for col in ("ship_date", "delivery_date")):
                lead = (pd.to_datetime(group["delivery_date"], errors="coerce") - pd.to_datetime(group["ship_date"], errors="coerce")).dt.days.dropna()
                if len(lead):
                    record["avg_lead_time_days"] = round(float(lead.mean()), 2)
            monthly_records.append(record)
        out["monthly"] = monthly_records

    if status_present and "vendor_name" in present:
        vendor_records = []
        for vendor, group in delivered.groupby("vendor_name", dropna=False):
            label = str(vendor).strip()
            if not label:
                continue
            record = {"vendor": label, "delivered": int(len(group)), "on_time": None, "on_time_rate": None}
            if has_dates:
                delivery = pd.to_datetime(group["delivery_date"], errors="coerce")
                promised = pd.to_datetime(group["promised_date"], errors="coerce")
                evaluable = delivery.notna() & promised.notna()
                if evaluable.any():
                    on_time = evaluable & (delivery <= promised)
                    record["on_time"] = int(on_time.sum())
                    record["on_time_rate"] = round(float(on_time.sum() / evaluable.sum()), 4)
            vendor_records.append(record)
        vendor_records.sort(key=lambda r: (r["on_time_rate"] if r["on_time_rate"] is not None else -1, r["delivered"]))
        out["vendors"] = vendor_records[:10]

    if all(col in present for col in ("delay_reason", "status", "delivery_date", "promised_date")):
        delivery = pd.to_datetime(clean["delivery_date"], errors="coerce")
        promised = pd.to_datetime(clean["promised_date"], errors="coerce")
        late = clean["status"].eq("Delivered") & delivery.notna() & promised.notna() & (delivery > promised)
        reasons = clean.loc[late, "delay_reason"].replace("", np.nan).dropna().value_counts().head(8)
        out["delay_reasons"] = [{"reason": str(k), "count": int(v)} for k, v in reasons.items()]

    return out


def analyze_partial_shipments(
    df: pd.DataFrame,
    *,
    min_fields: int = PARTIAL_MIN_FIELDS,
    require_core_fields: bool = True,
) -> PartialResult:
    if df is None:
        raise ValueError("Input dataframe is None")
    original = df.copy()
    original.columns = [str(col).strip() for col in original.columns]
    present = [col for col in RAW_COLUMNS if col in original.columns]
    if len(present) < min_fields:
        raise ValueError(
            f"部分运单模式至少需要 {min_fields} 个可识别字段；"
            f"当前识别到 {len(present)} 个：{', '.join(present) or '无'}"
        )
    if require_core_fields and not (set(present) & CORE_FIELDS):
        raise ValueError(
            "部分运单模式至少需要包含核心字段（shipment_id/booking_id/order_date/"
            "ship_date/customer_id/vendor_id/vendor_name/status）；"
            f"当前识别到：{', '.join(present) or '无'}"
        )

    raw_quality = assess_partial_quality(original, present, "raw")
    work = original[present].copy()
    for col in present:
        work[col] = work[col].map(clean_text)
    for col in present:
        work[f"_orig_{col}"] = original[col].map(clean_text)

    log: Dict[str, Any] = {
        "rows_in": int(len(work)),
        "columns_in": int(len(original.columns)),
        "fields_present": list(present),
        "fields_missing": [col for col in RAW_COLUMNS if col not in present],
        "field_fixes": {},
        "exact_duplicates_removed": 0,
        "conflicting_duplicate_groups": 0,
        "conflicting_duplicate_rows_removed": 0,
        "quarantined": 0,
        "rule_failures": {},
    }
    warnings: List[str] = []
    log["warnings"] = warnings

    # Canonicalize the fields that are actually available.  Missing fields are
    # never fabricated; if a field is absent it stays absent.
    raw_ids = {}
    for col in ("shipment_id", "booking_id", "customer_id", "vendor_id"):
        if col in present:
            raw_ids[col] = work[col].copy()
            work[col] = work[col].map(normalize_id)
    status_canon = pd.Series(pd.NA, index=work.index, dtype="object")
    if "status" in present:
        raw_status = work["status"].copy()
        status_canon = work["status"].map(canonicalize_status)
        work["status"] = status_canon.fillna(raw_status)
        log["field_fixes"]["status_canonicalized"] = int((raw_status != work["status"]).sum())
    for col, canon in (("origin_country", canonicalize_country), ("destination_country", canonicalize_country)):
        if col in present:
            raw = work[col].copy()
            values = work[col].map(canon)
            work[col] = values.fillna(raw)
            log["field_fixes"][f"{col}_canonicalized"] = int((raw != work[col]).sum())
    if "vendor_name" in present:
        raw = work["vendor_name"].copy()
        values = work["vendor_name"].map(canonicalize_vendor_name)
        if "vendor_id" in present:
            values = values.fillna(work["vendor_id"].map(VENDOR_BY_ID))
        work["vendor_name"] = values.fillna(raw)
        log["field_fixes"]["vendor_name_canonicalized"] = int((raw != work["vendor_name"]).sum())
    if "priority" in present:
        raw = work["priority"].copy()
        work["priority"] = work["priority"].map(canonicalize_priority).fillna(raw)
        log["field_fixes"]["priority_canonicalized"] = int((raw != work["priority"]).sum())
    for col in ("shipment_id", "booking_id"):
        if col in raw_ids:
            log["field_fixes"][f"{col}_normalized"] = int((raw_ids[col] != work[col]).sum())

    # Dates and numbers
    dates: Dict[str, pd.Series] = {}
    for col in DATE_COLUMNS:
        if col in present:
            raw = work[col].copy()
            parsed = parse_mixed_dates(raw)
            work[f"_bad_date_{col}"] = raw.ne("") & parsed.isna()
            dates[col] = parsed
            work[col] = parsed
    nums: Dict[str, pd.Series] = {}
    for col in NUMERIC_COLUMNS:
        if col in present:
            raw = work[col].copy()
            parsed = parse_numeric(raw)
            work[f"_bad_num_{col}"] = raw.ne("") & parsed.isna()
            nums[col] = parsed
            work[col] = parsed

    # Recompute the on-time flag when available; never trust it blindly.
    if "on_time_flag" in present:
        raw_flag = work["on_time_flag"].str.upper()
        actual_flag = pd.Series("", index=work.index, dtype="object")
        if "status" in present and "delivery_date" in dates and "promised_date" in dates:
            delivered_mask = work["status"].eq("Delivered")
            valid_delivery = delivered_mask & work["delivery_date"].notna() & work["promised_date"].notna()
            actual_flag.loc[valid_delivery] = np.where(
                work.loc[valid_delivery, "delivery_date"] <= work.loc[valid_delivery, "promised_date"],
                "Y",
                "N",
            )
            wrong_flag = valid_delivery & raw_flag.isin(["Y", "N"]) & raw_flag.ne(actual_flag)
            log["field_fixes"]["on_time_flag_recomputed"] = int(wrong_flag.sum())
        work["on_time_flag"] = actual_flag

    # Duplicate rows: exact duplicates on available governed fields.
    before = len(work)
    work = work.drop_duplicates(subset=present, keep="first")
    log["exact_duplicates_removed"] = int(before - len(work))

    if "shipment_id" in present:
        completeness_count = _complete_count(work, present)
        work["_complete_count"] = completeness_count
        work["_original_order"] = np.arange(len(work))
        keep_index: List[int] = []
        for shipment_id, group in work.loc[work["shipment_id"].ne("")].groupby("shipment_id", sort=False):
            if len(group) > 1:
                log["conflicting_duplicate_groups"] += 1
                log["conflicting_duplicate_rows_removed"] += int(len(group) - 1)
                survivor = group.sort_values(["_complete_count", "_original_order"], ascending=[False, True]).index[0]
                keep_index.append(survivor)
            else:
                keep_index.append(group.index[0])
        keep_index.extend(work.loc[work["shipment_id"].eq("")].index.tolist())
        work = work.loc[work.index.isin(keep_index)].sort_values("_original_order").reset_index(drop=True)
    else:
        work = work.reset_index(drop=True)
        warnings.append("数据中没有 shipment_id：无法按单号查重，只做了可用字段的整行去重。")

    # Re-align parsed/canonical series after the dedupe reset_index; otherwise
    # series built before dedupe would point at stale row labels.
    dates = {
        col: _date_col(work[col]) for col in present if col in DATE_COLUMNS
    }
    nums = {
        col: _num_col(work[col]) for col in present if col in NUMERIC_COLUMNS
    }
    status_canon = (
        work["status"].map(canonicalize_status)
        if "status" in present
        else pd.Series(pd.NA, index=work.index, dtype="object")
    )
    # Row-level reasons only for checks that can be evaluated.
    vendor_ok = _vendor_ok(work)
    # _row_reasons reads scalar values from each row; keep parsed series available.
    reason_lists = work.apply(
        lambda row: _row_reasons(
            row,
            present,
            dates=dates,
            nums=nums,
            status_canon=status_canon,
            vendor_ok=vendor_ok,
        ),
        axis=1,
    )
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

    # Derived indicators only where the necessary fields exist.
    if "status" in present and "delivery_date" in present and "promised_date" in present:
        clean["delay_days"] = np.where(
            clean["status"].eq("Delivered") & clean["delivery_date"].notna() & clean["promised_date"].notna(),
            (clean["delivery_date"] - clean["promised_date"]).dt.days,
            np.nan,
        )
    if "status" in present and "delivery_date" in present and "ship_date" in present:
        clean["lead_time_days"] = np.where(
            clean["status"].eq("Delivered") & clean["delivery_date"].notna() & clean["ship_date"].notna(),
            (clean["delivery_date"] - clean["ship_date"]).dt.days,
            np.nan,
        )
    if "order_date" in present:
        clean["order_month"] = clean["order_date"].dt.strftime("%Y-%m")

    derived = [col for col in ("delay_days", "lead_time_days", "order_month") if col in clean.columns]
    clean = clean.loc[:, present + derived]
    quarantine_cols = present + ["quarantine_reasons"]
    quarantined = quarantined.loc[:, quarantine_cols]

    log["rows_after_dedupe"] = int(len(work))
    log["quarantined"] = int(len(quarantined))
    log["rows_out"] = int(len(clean))
    log["rule_failures_total_rows"] = int(len(quarantined))

    clean_quality = assess_partial_quality(clean, present, "clean")
    business = _partial_business(clean, present)
    return PartialResult(
        clean=clean.reset_index(drop=True),
        quarantine=quarantined.reset_index(drop=True),
        quality={"raw": raw_quality, "clean": clean_quality},
        business=business,
        log=log,
        available_fields=present,
        missing_fields=[col for col in RAW_COLUMNS if col not in present],
    )
