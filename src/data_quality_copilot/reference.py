"""Reference data, column policy and alias tables for the quality copilot.

The alias tables are deliberately explicit: they make the data-quality rules
explainable (a core interview talking point). In a production deployment they
would move to a governed reference-data service.
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Mapping

VERSION = "0.6.0"

# ---------------------------------------------------------------------------
# Column policy
# ---------------------------------------------------------------------------
RAW_COLUMNS: List[str] = [
    "shipment_id",
    "booking_id",
    "order_date",
    "ship_date",
    "promised_date",
    "delivery_date",
    "customer_id",
    "vendor_id",
    "vendor_name",
    "origin_country",
    "destination_country",
    "status",
    "quantity",
    "weight_kg",
    "cost_usd",
    "priority",
    "delay_reason",
    "on_time_flag",
]

DATE_COLUMNS: List[str] = [
    "order_date",
    "ship_date",
    "promised_date",
    "delivery_date",
]

NUMERIC_COLUMNS: List[str] = ["quantity", "weight_kg", "cost_usd"]

# Completeness / validity are judged against these 14 business-critical fields.
REQUIRED_COLUMNS: List[str] = [
    "shipment_id",
    "booking_id",
    "order_date",
    "ship_date",
    "promised_date",
    "status",
    "quantity",
    "weight_kg",
    "cost_usd",
    "customer_id",
    "vendor_id",
    "vendor_name",
    "origin_country",
    "destination_country",
]

DERIVED_COLUMNS: List[str] = ["delay_days", "lead_time_days", "order_month"]

# Values that mean "no value" after trimming. "TBD"/"unknown" are NOT treated
# as missing; they count as present but invalid, which is the more useful
# message for an analyst reviewing the file.
MISSING_TOKENS = {"", "nan", "none", "null", "n/a", "na"}

# ---------------------------------------------------------------------------
# Alias tables (case-insensitive, internal whitespace collapsed)
# ---------------------------------------------------------------------------
COUNTRY_VARIANTS: Dict[str, List[str]] = {
    "China": ["China", "china", "CHN", "P.R. China", "People's Republic of China"],
    "Hong Kong": ["Hong Kong", "hong kong", "HK", "Hong Kong SAR", "Hong Kong, China"],
    "United States": ["United States", "USA", "U.S.A.", "United States of America", "us"],
    "Germany": ["Germany", "germany", "DE", "Deutschland"],
    "Vietnam": ["Vietnam", "vietnam", "Viet Nam", "VN"],
    "Japan": ["Japan", "japan", "JP"],
    "Singapore": ["Singapore", "singapore", "SG"],
    "United Kingdom": ["United Kingdom", "UK", "U.K.", "Great Britain", "united kingdom"],
    "Netherlands": ["Netherlands", "netherlands", "NL", "The Netherlands"],
    "Malaysia": ["Malaysia", "malaysia", "MY"],
}

VENDOR_VARIANTS: Dict[str, List[str]] = {
    "Global Freight Co.": ["Global Freight Co.", "global freight co", "GLOBAL FREIGHT CO.", "Global  Freight Co", "Global Freight"],
    "BlueOcean Logistics": ["BlueOcean Logistics", "blueocean logistics", "Blue Ocean Logistics", "BLUEOcean LOGISTICS", "blueocean"],
    "Ningbo Star Shipping": ["Ningbo Star Shipping", "ningbo star shipping", "Ningbo  Star Shipping", "NINGBO STAR SHIPPING"],
    "Pacific Link Logistics": ["Pacific Link Logistics", "pacific link logistics", "Pacific Link", "PACIFIC LINK LOGISTICS"],
    "Atlas Air Cargo": ["Atlas Air Cargo", "atlas air cargo", "Atlas Air", "ATLAS AIR CARGO"],
    "Rhine-Danube Forwarding": ["Rhine-Danube Forwarding", "rhine-danube forwarding", "Rhine Danube Forwarding", "RHINE-DANUBE FORWARDING"],
    "Saigon Port Express": ["Saigon Port Express", "saigon port express", "Saigon Express", "SAIGON PORT EXPRESS"],
    "North Sea Consolidators": ["North Sea Consolidators", "north sea consolidators", "NorthSea Consolidators", "NORTH SEA CONSOLIDATORS"],
}

VENDOR_BY_ID: Dict[str, str] = {
    "VEND-01": "Global Freight Co.",
    "VEND-02": "BlueOcean Logistics",
    "VEND-03": "Ningbo Star Shipping",
    "VEND-04": "Pacific Link Logistics",
    "VEND-05": "Atlas Air Cargo",
    "VEND-06": "Rhine-Danube Forwarding",
    "VEND-07": "Saigon Port Express",
    "VEND-08": "North Sea Consolidators",
}

STATUS_VARIANTS: Dict[str, List[str]] = {
    "Delivered": ["Delivered", "delivered", "DELIVERED", "Delivered ", "complete", "Completed"],
    "In Transit": ["In Transit", "in transit", "IN TRANSIT", "in-transit", "Transit"],
    "Cancelled": ["Cancelled", "cancelled", "Canceled", "canceled", "CANCELLED"],
    "Exception": ["Exception", "exception", "EXCEPTION", "On Hold"],
}

PRIORITY_VARIANTS: Dict[str, List[str]] = {
    "High": ["High", "high", "HIGH", "P1"],
    "Medium": ["Medium", "medium", "MED", "P2"],
    "Low": ["Low", "low", "LOW", "P3"],
}


def alias_key(value: object) -> str:
    """Normalize a human label for alias lookup."""
    if value is None:
        return ""
    if isinstance(value, float) and value != value:  # NaN
        return ""
    return re.sub(r"\s+", " ", str(value).strip()).casefold()


def _build_alias_map(groups: Dict[str, List[str]]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for canonical, variants in groups.items():
        for variant in variants:
            key = alias_key(variant)
            if key in out and out[key] != canonical:
                raise ValueError(f"alias collision for {variant!r}")
            out[key] = canonical
    return out


COUNTRY_ALIASES: Dict[str, str] = _build_alias_map(COUNTRY_VARIANTS)
VENDOR_ALIASES: Dict[str, str] = _build_alias_map(VENDOR_VARIANTS)
STATUS_ALIASES: Dict[str, str] = _build_alias_map(STATUS_VARIANTS)
PRIORITY_ALIASES: Dict[str, str] = _build_alias_map(PRIORITY_VARIANTS)

COUNTRY_VALUES = list(COUNTRY_VARIANTS.keys())
VENDOR_VALUES = list(VENDOR_VARIANTS.keys())
STATUS_VALUES = list(STATUS_VARIANTS.keys())
PRIORITY_VALUES = list(PRIORITY_VARIANTS.keys())


def extend_reference(
    countries: Iterable[str] = (),
    vendors: Mapping[str, str] | None = None,
) -> None:
    """Add dataset-specific reference data without changing rule semantics.

    Useful when a real source uses a different set of governed countries or
    vendors. The alias maps are mutated in place because cleaning.py imports
    the same dict objects. Existing entries win; this function only adds.
    """
    for country in countries:
        label = str(country).strip()
        if label:
            COUNTRY_VARIANTS.setdefault(label, [label])

    for vendor_id, vendor_name in (vendors or {}).items():
        label = str(vendor_name).strip()
        if not label:
            continue
        VENDOR_BY_ID[str(vendor_id)] = label
        VENDOR_VARIANTS.setdefault(label, [label])

    COUNTRY_ALIASES.clear()
    COUNTRY_ALIASES.update(_build_alias_map(COUNTRY_VARIANTS))
    VENDOR_ALIASES.clear()
    VENDOR_ALIASES.update(_build_alias_map(VENDOR_VARIANTS))
    COUNTRY_VALUES[:] = list(COUNTRY_VARIANTS.keys())
    VENDOR_VALUES[:] = list(VENDOR_VARIANTS.keys())
