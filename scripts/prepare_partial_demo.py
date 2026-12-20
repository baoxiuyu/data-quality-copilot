"""Build an 8-column, alias-named shipment export from the synthetic sample.

The demo is intentionally incomplete: it keeps enough fields to evaluate
delivery performance, vendor comparison and date logic, while dropping cost,
quantity, weight, origin/destination, priority, delay reason and the on-time
flag.  Run the CLI with ``--mode auto`` to see partial-schema mode.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "shipments_raw.csv"
TARGET = ROOT / "data" / "shipments_partial_demo.csv"

COLUMNS = {
    "shipment_id": "Shipment ID",
    "order_date": "Order Date",
    "ship_date": "Ship Date",
    "promised_date": "Promised Date",
    "delivery_date": "Delivery Date",
    "vendor_name": "Vendor Name",
    "status": "Status",
    "customer_id": "Customer ID",
}


def main() -> None:
    frame = pd.read_csv(SOURCE, dtype=str, keep_default_na=False)
    subset = frame[list(COLUMNS)].rename(columns=COLUMNS)
    subset.to_csv(TARGET, index=False, encoding="utf-8-sig")
    print(f"wrote {TARGET} ({len(subset)} rows, {len(subset.columns)} columns)")


if __name__ == "__main__":
    main()
