"""Business aggregation for the analysis-ready shipment table.

These are small, deterministic aggregations so the LLM only has to explain
precomputed numbers rather than invent them.
"""
from __future__ import annotations

from typing import Any, Dict

import numpy as np
import pandas as pd


def _none_or_float(value: Any) -> Any:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if math_is_nan(f):
        return None
    return f


def math_is_nan(value: float) -> bool:
    return value != value


def build_business_summary(clean: pd.DataFrame) -> Dict[str, Any]:
    delivered = clean.loc[clean["status"].eq("Delivered")].copy()
    delivered["is_on_time"] = delivered["on_time_flag"].eq("Y").astype(int)

    total_shipments = int(len(clean))
    delivered_count = int(len(delivered))
    on_time_count = int(delivered["is_on_time"].sum()) if delivered_count else 0
    late = delivered.loc[delivered["is_on_time"].eq(0)]
    on_time_rate = float(on_time_count / delivered_count) if delivered_count else None
    late_avg_delay = _none_or_float(late["delay_days"].mean()) if len(late) else None
    avg_lead = _none_or_float(delivered["lead_time_days"].mean()) if delivered_count else None

    monthly_records = []
    if delivered_count:
        monthly = (
            delivered.groupby("order_month", dropna=True)
            .agg(
                delivered=("shipment_id", "size"),
                on_time=("is_on_time", "sum"),
                avg_lead_time_days=("lead_time_days", "mean"),
            )
            .reset_index()
            .sort_values("order_month")
        )
        for row in monthly.itertuples(index=False):
            monthly_records.append(
                {
                    "month": str(row.order_month),
                    "delivered": int(row.delivered),
                    "on_time": int(row.on_time),
                    "on_time_rate": round(float(row.on_time / row.delivered), 4),
                    "avg_lead_time_days": None
                    if math_is_nan(float(row.avg_lead_time_days))
                    else round(float(row.avg_lead_time_days), 2),
                }
            )

    vendor_records = []
    if delivered_count:
        vendors = (
            delivered.groupby("vendor_name")
            .agg(delivered=("shipment_id", "size"), on_time=("is_on_time", "sum"))
            .reset_index()
        )
        vendors["on_time_rate"] = vendors["on_time"] / vendors["delivered"]
        vendors = vendors.sort_values(["on_time_rate", "delivered"]).head(10)
        for row in vendors.itertuples(index=False):
            vendor_records.append(
                {
                    "vendor": str(row.vendor_name),
                    "delivered": int(row.delivered),
                    "on_time": int(row.on_time),
                    "on_time_rate": round(float(row.on_time_rate), 4),
                }
            )

    delay_reasons = []
    if len(late):
        reasons = (
            late["delay_reason"]
            .replace("", np.nan)
            .dropna()
            .value_counts()
            .head(8)
        )
        delay_reasons = [{"reason": str(k), "count": int(v)} for k, v in reasons.items()]

    status_counts = {
        str(k): int(v)
        for k, v in clean["status"].value_counts().sort_index().items()
    }

    return {
        "total_shipments": total_shipments,
        "delivered_shipments": delivered_count,
        "on_time_shipments": on_time_count,
        "on_time_rate": None if on_time_rate is None else round(on_time_rate, 4),
        "late_shipments": int(delivered_count - on_time_count),
        "late_avg_delay_days": None if late_avg_delay is None else round(late_avg_delay, 2),
        "avg_lead_time_days": None if avg_lead is None else round(avg_lead, 2),
        "total_cost_usd": round(float(clean["cost_usd"].sum()), 2),
        "total_weight_kg": round(float(clean["weight_kg"].sum()), 1),
        "status_counts": status_counts,
        "monthly": monthly_records,
        "vendors": vendor_records,
        "delay_reasons": delay_reasons,
    }
