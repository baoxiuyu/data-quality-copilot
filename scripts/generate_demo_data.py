#!/usr/bin/env python3
"""Create a reproducible, intentionally dirty shipment-operations CSV.

The data is synthetic. The seed is fixed so the README and tests can be
re-run and the same quality issues will appear.
"""
from __future__ import annotations

import csv
import json
import random
import sys
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from data_quality_copilot.reference import (  # noqa: E402
    COUNTRY_VARIANTS,
    PRIORITY_VARIANTS,
    RAW_COLUMNS,
    STATUS_VARIANTS,
    VENDOR_BY_ID,
    VENDOR_VARIANTS,
)

SEED = 20261217
MONTH_ABBR = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
VENDOR_LATE_PROP = {
    "VEND-01": 0.14,
    "VEND-02": 0.08,
    "VEND-03": 0.18,
    "VEND-04": 0.31,
    "VEND-05": 0.22,
    "VEND-06": 0.19,
    "VEND-07": 0.26,
    "VEND-08": 0.30,
}
ORIGIN_WEIGHTS = [("China", 38), ("Hong Kong", 18), ("Vietnam", 14), ("Japan", 10), ("Singapore", 8), ("Germany", 6), ("Netherlands", 3), ("United States", 3)]
DEST_WEIGHTS = [("United States", 34), ("Germany", 17), ("United Kingdom", 13), ("Netherlands", 10), ("Malaysia", 9), ("Japan", 7), ("Singapore", 5), ("Hong Kong", 3), ("China", 2)]
MONTH_LATE_FACTOR = {1: 1.05, 2: 1.15, 3: 1.00, 4: 1.00, 5: 0.95, 6: 0.95, 7: 0.95, 8: 0.95, 9: 0.90, 10: 1.05, 11: 0.95, 12: 1.10}

rng = random.Random(SEED)


def get(item: date | str) -> date | str:
    return item


def fmt_date(d: date) -> str:
    kind = rng.random()
    if kind < 0.48:
        return d.strftime("%Y-%m-%d")
    if kind < 0.70:
        return d.strftime("%d/%m/%Y")
    if kind < 0.86:
        return f"{d.day} {MONTH_ABBR[d.month]} {d.year}"
    return f"{MONTH_ABBR[d.month]} {d.day}, {d.year}"


def clean_raw_dates(row: dict) -> bool:
    return all(isinstance(row[k], date) for k in ("order_date", "ship_date", "promised_date"))


def weighted_choice(items: list[tuple[str, int]]) -> str:
    values, weights = zip(*items)
    return rng.choices(values, weights=weights, k=1)[0]


def variant(group: dict[str, list[str]], canonical: str) -> str:
    return rng.choice(group[canonical])


def build_base_rows(n: int) -> list[dict]:
    rows: list[dict] = []
    for i in range(1, n + 1):
        order = date(2025, 1, 1) + timedelta(days=rng.randint(0, 364))
        promised = order + timedelta(days=rng.randint(8, 22))
        ship = order + timedelta(days=rng.randint(0, 5))
        status = rng.choices(
            ["Delivered", "In Transit", "Cancelled", "Exception"],
            weights=[80, 9, 6, 5],
            k=1,
        )[0]
        delivery = None
        delay_reason = ""
        if status == "Delivered":
            vendor_id = rng.choice(list(VENDOR_BY_ID))
        else:
            vendor_id = rng.choice(list(VENDOR_BY_ID))
        if status == "Delivered":
            late_prop = VENDOR_LATE_PROP[vendor_id] * MONTH_LATE_FACTOR[order.month]
            is_late = rng.random() < late_prop
            if is_late:
                late_days = rng.choices([1, 2, 3, 5, 8, 12, 16], weights=[4, 5, 4, 4, 3, 2, 1], k=1)[0]
                delivery = promised + timedelta(days=late_days)
                delay_reason = rng.choice(["Customs", "Weather", "Carrier", "Port congestion", "Documentation"])
            else:
                delivery = promised - timedelta(days=rng.randint(0, 3))
        vendor_name = variant(VENDOR_VARIANTS, VENDOR_BY_ID[vendor_id])
        origin = weighted_choice(ORIGIN_WEIGHTS)
        dest = weighted_choice(DEST_WEIGHTS)
        while dest == origin:
            dest = weighted_choice(DEST_WEIGHTS)
        weight = round(rng.uniform(5.0, 1200.0), 1)
        rate = rng.uniform(1.6, 7.8)
        cost = round(weight * rate + rng.uniform(20, 180), 2)
        on_time = ""
        if status == "Delivered":
            on_time = "Y" if delivery <= promised else "N"

        rows.append(
            {
                "shipment_id": f"SHP-2025-{i:04d}",
                "booking_id": f"BK-2025-{i:05d}",
                "order_date": order,
                "ship_date": ship,
                "promised_date": promised,
                "delivery_date": delivery if delivery is not None else "",
                "customer_id": f"CUST-{rng.randint(1, 24):02d}",
                "vendor_id": vendor_id,
                "vendor_name": vendor_name,
                "origin_country": variant(COUNTRY_VARIANTS, origin),
                "destination_country": variant(COUNTRY_VARIANTS, dest),
                "status": variant(STATUS_VARIANTS, status),
                "quantity": rng.randint(1, 36),
                "weight_kg": weight,
                "cost_usd": cost,
                "priority": variant(PRIORITY_VARIANTS, rng.choices(["High", "Medium", "Low"], weights=[20, 50, 30], k=1)[0]),
                "delay_reason": delay_reason,
                "on_time_flag": on_time,
            }
        )
    return rows


def main() -> None:
    n = 720
    rows = build_base_rows(n)
    injections: dict[str, int] = {}

    def set_missing(count: int, key: str, pool: list[int] | None = None) -> None:
        candidates = pool if pool is not None else list(range(len(rows)))
        picked = rng.sample(candidates, min(count, len(candidates)))
        for idx in picked:
            rows[idx][key] = rng.choice(["", "N/A", "nan"])
        injections[f"missing_{key}"] = len(picked)

    set_missing(14, "order_date")
    set_missing(10, "promised_date")
    set_missing(8, "ship_date")
    set_missing(6, "customer_id")
    set_missing(4, "origin_country")
    set_missing(3, "destination_country")
    set_missing(3, "vendor_name")
    set_missing(2, "vendor_id")
    set_missing(3, "weight_kg")
    set_missing(2, "cost_usd")
    delivered = [i for i, row in enumerate(rows) if row["status"] in STATUS_VARIANTS["Delivered"]]
    set_missing(7, "delivery_date", delivered)

    # Wrong date ordering
    candidates = [i for i in range(len(rows)) if clean_raw_dates(rows[i])]
    for idx in rng.sample(candidates, 5):
        rows[idx]["promised_date"] = rows[idx]["order_date"] - timedelta(days=3)
    for idx in rng.sample(candidates, 4):
        rows[idx]["ship_date"] = rows[idx]["order_date"] - timedelta(days=2)
    candidates_delivered = [
        i for i in range(len(rows))
        if rows[i]["status"] in STATUS_VARIANTS["Delivered"]
        and isinstance(rows[i]["delivery_date"], date)
        and isinstance(rows[i]["ship_date"], date)
    ]
    for idx in rng.sample(candidates_delivered, 4):
        rows[idx]["delivery_date"] = rows[idx]["ship_date"] - timedelta(days=1)
    injections["date_order_defects"] = 13

    # Invalid date tokens
    bad_dates = ["2025-02-30", "not-a-date", "31/04/2025", "2025/13/40", "2025-06-31"]
    candidates = [i for i, row in enumerate(rows) if row["shipment_id"] and row["order_date"]]
    for key, count in (("order_date", 3), ("promised_date", 2), ("ship_date", 2)):
        avail = [i for i in candidates if isinstance(rows[i][key], date)]
        for idx in rng.sample(avail, count):
            rows[idx][key] = rng.choice(bad_dates)
    deliveries = [i for i in candidates_delivered if isinstance(rows[i]["delivery_date"], date)]
    for idx in rng.sample(deliveries, 2):
        rows[idx]["delivery_date"] = rng.choice(bad_dates)
    injections["invalid_date_tokens"] = 9

    # Invalid numerics
    for key, bad_values, count in (
        ("quantity", ["0", "-3", "tbd"], 7),
        ("weight_kg", ["0", "-5", "heavy"], 5),
        ("cost_usd", ["-100", "unknown", "pending"], 6),
    ):
        avail = list(range(len(rows)))
        for idx, value in zip(rng.sample(avail, count), (bad_values * 2)[:count]):
            rows[idx][key] = value
    injections["invalid_numeric_tokens"] = 18

    # Unknown domains
    for idx in rng.sample(range(len(rows)), 3):
        rows[idx]["status"] = "Pending Review"
    for idx in rng.sample(range(len(rows)), 2):
        rows[idx]["origin_country"] = "Atlantis"
    for idx in rng.sample(range(len(rows)), 2):
        rows[idx]["vendor_id"] = "VEND-99"
        rows[idx]["vendor_name"] = "Mystery Logistics"
    injections["unknown_status"] = 3
    injections["unknown_country"] = 2
    injections["unknown_vendor"] = 2

    # Cancelled but still holds a delivery date
    candidates = [
        i for i, row in enumerate(rows)
        if row["status"] in STATUS_VARIANTS["Delivered"]
        and isinstance(row["delivery_date"], date)
    ]
    for idx in rng.sample(candidates, 4):
        rows[idx]["status"] = "Cancelled"
    injections["cancelled_with_delivery_date"] = 4

    # Delivered but delivery date missing (already injected 7 on delivery_date above;
    # make some of them specifically delivered).
    delivered_now = [
        i for i, row in enumerate(rows)
        if row["status"] in STATUS_VARIANTS["Delivered"]
    ]
    for idx in rng.sample(delivered_now, 5):
        rows[idx]["delivery_date"] = ""
    injections["delivered_missing_delivery_date"] = 5

    # Explicit on-time flag disagrees with the dates
    candidates = [
        i for i, row in enumerate(rows)
        if row["status"] in STATUS_VARIANTS["Delivered"]
        and isinstance(row["delivery_date"], date)
        and row.get("on_time_flag") in {"Y", "N"}
    ]
    for idx in rng.sample(candidates, 8):
        rows[idx]["on_time_flag"] = "N" if rows[idx]["on_time_flag"] == "Y" else "Y"
    injections["on_time_flag_mismatch"] = 8

    # ID case/whitespace for normalisation testing
    for idx in rng.sample(range(len(rows)), 18):
        rows[idx]["shipment_id"] = f"  {rows[idx]['shipment_id'].lower()} "
    for idx in rng.sample(range(len(rows)), 8):
        rows[idx]["booking_id"] = rows[idx]["booking_id"].lower().replace("bk-", " bk-")

    # convert date objects to mixed human-readable formats and numbers to strings
    def render(cell: object) -> str:
        if isinstance(cell, date):
            return fmt_date(cell)
        if isinstance(cell, float):
            return f"{cell:.2f}" if cell % 1 else str(int(cell))
        return str(cell)

    raw_rows: list[dict[str, str]] = [
        {key: render(value) for key, value in row.items()} for row in rows
    ]

    # Exact duplicates
    duplicate_indices = rng.sample(range(len(raw_rows)), 14)
    for idx in duplicate_indices:
        raw_rows.append(deepcopy(raw_rows[idx]))
    injections["exact_duplicates"] = 14

    # Conflicting duplicate copies: same shipment_id but a different cost / quantity.
    candidates = [i for i in range(n) if i not in set(duplicate_indices)]
    for idx in rng.sample(candidates, 6):
        copy = deepcopy(raw_rows[idx])
        try:
            copy["cost_usd"] = f"{float(copy['cost_usd']) + 37.5:.2f}"
        except ValueError:
            copy["cost_usd"] = "1999.00"
        copy["quantity"] = "99"
        raw_rows.append(copy)
    injections["conflicting_duplicates"] = 6

    out = ROOT / "data" / "shipments_raw.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=RAW_COLUMNS)
        writer.writeheader()
        for row in raw_rows:
            writer.writerow({column: row[column] for column in RAW_COLUMNS})

    (ROOT / "data" / "injected_issues.json").write_text(
        json.dumps(
            {
                "seed": SEED,
                "base_rows": n,
                "output_rows": len(raw_rows),
                "injected": injections,
                "note": "合成演示数据；不是真实客户或业务明细。",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"wrote {out} ({len(raw_rows)} rows, seed={SEED})")
    print(json.dumps(injections, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
