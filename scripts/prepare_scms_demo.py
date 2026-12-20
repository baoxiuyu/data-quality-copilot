"""Map the public USAID SCMS delivery history into the demo schema.

Source: USAID SCMS Delivery History Dataset (2015-09-29 snapshot), a public
supply-chain dataset with 10,324 delivery line items. The original file is
stored in data/raw/ for reproducibility.

Why an adapter is needed
------------------------
The copilot's schema is deliberately small (18 columns). Real systems rarely
match it exactly. This adapter:

1. keeps Direct Drop shipments (4,920 rows) because their order dates are
   meaningful; From RDC rows have no PO-to-vendor date;
2. maps four procurement milestones onto the schema:
      PQ First Sent to Client Date -> order_date
      PO Sent to Vendor Date      -> ship_date   (shipment initiation proxy)
      Scheduled Delivery Date     -> promised_date
      Delivered to Client Date    -> delivery_date
   The original data has no true ship date; this limitation is disclosed in
   docs/REAL_DATA_DEMO.md and the rendered report;
3. uses Country as a client grouping key (the source has no customer master);
4. treats every row as Delivered because Delivered to Client Date exists for
   every source row; on_time_flag is derived by the copilot, not copied;
5. infers origin country from Manufacturing Site only where the site text
   identifies it. Unresolved sites are left blank so they are quarantined as
   missing_required:origin_country rather than guessed silently.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from data_quality_copilot.reference import RAW_COLUMNS, extend_reference  # noqa: E402

DEFAULT_RAW = ROOT / "data" / "raw" / "scms_delivery_history_20150929.csv"
DEFAULT_OUT = ROOT / "data" / "scms_direct_drop_mapped.csv"
DEFAULT_SUMMARY = ROOT / "data" / "scms_mapping_summary.json"
DEFAULT_REFERENCE = ROOT / "data" / "scms_reference.json"

# Only sites with an explicit country/state or unambiguous location in their
# name are mapped. Everything else stays blank and is visible in quality stats.
SITE_COUNTRY = {
    "Aurobindo Unit III, India": "India",
    "Mylan (formerly Matrix) Nashik": "India",
    "Hetero Unit III Hyderabad IN": "India",
    "Cipla, Goa, India": "India",
    "Strides, Bangalore, India.": "India",
    "ABBVIE Ludwigshafen Germany": "Germany",
    "Inverness Japan": "Japan",
    "ABBVIE (Abbott) Logis. UK": "United Kingdom",
    "BMS Meymac, France": "France",
    "Aspen-OSD, Port Elizabeth, SA": "South Africa",
    "MSD, Haarlem, NL": "Netherlands",
    "Standard Diagnostics, Korea": "South Korea",
    "Aurobindo Unit VII, IN": "India",
    "KHB Test Kit Facility, Shanghai China": "China",
    "Emcure Plot No.P-2, I.T-B.T. Park, Phase II, MIDC, Hinjwadi, Pune, India": "India",
    "GSK Mississauga (Canada)": "Canada",
    "Janssen-Cilag, Latina, IT": "Italy",
    "Micro labs, Verna, Goa, India": "India",
    "Cipla, Kurkumbh, India": "India",
    "Roche Basel": "Switzerland",
    "Hetero, Jadcherla, unit 5, IN": "India",
    "Pacific Biotech, Thailand": "Thailand",
    "Cipla, Patalganga, India": "India",
    "Ranbaxy, Paonta Shahib, India": "India",
    "GSK Ware (UK)": "United Kingdom",
    "ABBVIE GmbH & Co.KG Wiesbaden": "Germany",
    "Gilead(Nycomed) Oranienburg DE": "Germany",
    "ABBVIE (Abbott) France": "France",
    "Bristol-Myers Squibb Anagni IT": "Italy",
    "Mylan,  H-12 & H-13, India": "India",
    "MSD Midrand, J'burg, SA": "South Africa",
    "GSK Cape Town Factory (South Africa)": "South Africa",
    "Roche Madrid": "Spain",
    "Cipla Ltd A-42 MIDC Mahar. IN": "India",
    "BMS Evansville, US": "United States",
    "Premier Med. Corp Ltd. India": "India",
    "GSK Aranda": "Spain",
    "Boehringer Ing., Koropi, GR": "Greece",
    "Orasure Technologies, Inc USA": "United States",
    "BI, Ingelheim, Germany": "Germany",
    "MSD Elkton USA": "United States",
    "Inverness USA": "United States",
    "MSD Manati, Puerto Rico, (USA)": "Puerto Rico",
    "Novartis Pharma Suffern, USA": "United States",
    "Micro Labs, Hosur, India": "India",
    "Macleods Daman Plant INDIA": "India",
    "ABBVIE (Abbott) St. P'burg USA": "United States",
    "GSK Crawley": "United Kingdom",
    "Boehringer Ingelheim Roxane US": "United States",
    "Novartis Pharma AG, Switzerland": "Switzerland",
    "Ipca Dadra/Nagar Haveli IN": "India",
    "Micro Labs Ltd. (Brown & Burk), India": "India",
    "MSD Patheon, Canada": "Canada",
    "GSK, U1, Poznan, Poland": "Poland",
    "Ranbaxy Fine Chemicals LTD": "India",
    "EY Laboratories, USA": "United States",
    "Medopharm Malur Factory, INDIA": "India",
    "ABBVIE (Abbott) Japan Co. Ltd.": "Japan",
    "Janssen Ortho LLC, Puerto Rico": "Puerto Rico",
    "Guilin OSD site, No 17, China": "China",
    "MSD South Granville Australia": "Australia",
    "Gland Pharma Ltd Pally Factory": "India",
    "OMEGA Diagnostics, UK": "United Kingdom",
    "Meditab (for Cipla) Daman IN": "India",
    "Weifa A.S., Hausmanngt. 6, P.O. Box 9113 GrÃ¸nland, 0133, Oslo, Norway": "Norway",
    "Medochemie Factory A, CY": "Cyprus",
    "Remedica, Limassol, Cyprus": "Cyprus",
    "GSK Barnard Castle UK": "United Kingdom",
    "Gland Pharma, Hyderabad, IN": "India",
    "Mepro Pharm Wadhwan Unit II": "India",
    "Ranbaxy per Shasun Pharma": "India",
    "Ranbaxy per Shasun Pharma Ltd": "India",
    "MedMira Inc.": "Canada",
}

DATE_SOURCE_COLUMNS = [
    "PQ First Sent to Client Date",
    "PO Sent to Vendor Date",
    "Scheduled Delivery Date",
    "Delivered to Client Date",
]

# Source phrases that mean "no usable date" (kept in source, converted to blank).
NON_DATE_TOKENS = {"", "pre-pq process", "date not captured", "n/a - from rdc"}


def parse_date_column(series: pd.Series) -> pd.Series:
    """Parse the mixed US-style date strings into ISO dates or blank."""
    text = series.fillna("").astype(str).str.strip()
    text = text.mask(text.str.casefold().isin(NON_DATE_TOKENS), "")
    parsed = pd.to_datetime(text, errors="coerce", dayfirst=False, format="mixed")
    return parsed.dt.strftime("%Y-%m-%d").fillna("")


def build(source: Path, output: Path, summary_path: Path, reference_path: Path) -> None:
    df = pd.read_csv(source, dtype=str, keep_default_na=False, encoding="latin1")
    direct = df[df["Fulfill Via"].eq("Direct Drop")].copy()

    # Dates: keep the mapping explicit so the report can describe it.
    order = parse_date_column(direct["PQ First Sent to Client Date"])
    ship = parse_date_column(direct["PO Sent to Vendor Date"])
    promised = pd.to_datetime(
        direct["Scheduled Delivery Date"], errors="coerce", format="%d-%b-%y"
    ).dt.strftime("%Y-%m-%d").fillna("")
    delivered = pd.to_datetime(
        direct["Delivered to Client Date"], errors="coerce", format="%d-%b-%y"
    ).dt.strftime("%Y-%m-%d").fillna("")

    # Stable vendor IDs for this dataset, plus all observed destination/origin
    # country labels. extend_reference mutates the shared alias maps.
    vendor_ids = {
        f"SCMS-V{i:03d}": name
        for i, name in enumerate(sorted(direct["Vendor"].unique()), start=1)
    }
    id_by_name = {name: vid for vid, name in vendor_ids.items()}
    origin = direct["Manufacturing Site"].map(SITE_COUNTRY).fillna("")
    countries = sorted(set(direct["Country"]) | {c for c in origin if c})
    extend_reference(countries=countries, vendors=vendor_ids)

    unresolved = (
        direct.loc[origin.eq(""), "Manufacturing Site"]
        .value_counts()
        .rename_axis("site")
        .reset_index(name="rows")
    )
    summary = {
        "source_rows": int(len(df)),
        "direct_drop_rows": int(len(direct)),
        "unresolved_origin_rows": int(origin.eq("").sum()),
        "unresolved_origin_sites": unresolved.to_dict(orient="records"),
        "date_blank_counts": {
            "order_date": int(order.eq("").sum()),
            "ship_date": int(ship.eq("").sum()),
            "promised_date": int(promised.eq("").sum()),
            "delivery_date": int(delivered.eq("").sum()),
        },
        "mapping": {
            "order_date": "PQ First Sent to Client Date",
            "ship_date": "PO Sent to Vendor Date (shipment initiation proxy)",
            "promised_date": "Scheduled Delivery Date",
            "delivery_date": "Delivered to Client Date",
            "customer_id": "Country (client grouping surrogate)",
            "vendor_id": "SCMS-V### generated",
            "origin_country": "Manufacturing Site, explicit locations only",
            "status": "Delivered (all rows have Delivered to Client Date)",
        },
    }
    reference = {
        "countries": countries,
        "vendors": vendor_ids,
        "notes": "Generated by scripts/prepare_scms_demo.py for the real-data demo.",
    }

    mapped = pd.DataFrame(
        {
            "shipment_id": "SCMS-" + direct["ID"].str.strip(),
            "booking_id": direct["PO / SO #"].str.strip(),
            "order_date": order,
            "ship_date": ship,
            "promised_date": promised,
            "delivery_date": delivered,
            "customer_id": direct["Country"].str.strip(),
            "vendor_id": direct["Vendor"].map(id_by_name),
            "vendor_name": direct["Vendor"].str.strip(),
            "origin_country": origin,
            "destination_country": direct["Country"].str.strip(),
            "status": "Delivered",
            "quantity": direct["Line Item Quantity"].str.strip(),
            "weight_kg": direct["Weight (Kilograms)"].str.strip(),
            "cost_usd": direct["Freight Cost (USD)"].str.strip(),
            "priority": "",
            "delay_reason": "",
            "on_time_flag": "",
        }
    )
    mapped = mapped.loc[:, RAW_COLUMNS]
    output.parent.mkdir(parents=True, exist_ok=True)
    mapped.to_csv(output, index=False, encoding="utf-8")
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    reference_path.write_text(
        json.dumps(reference, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"wrote {output} ({len(mapped)} rows)")
    print(f"wrote {summary_path}")
    print(f"wrote {reference_path}")
    print(
        f"unresolved origin: {summary['unresolved_origin_rows']}/"
        f"{summary['direct_drop_rows']} rows; blank order/ship dates: "
        f"{summary['date_blank_counts']['order_date']}/"
        f"{summary['date_blank_counts']['ship_date']}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_RAW)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--summary", type=Path, default=DEFAULT_SUMMARY)
    parser.add_argument("--reference", type=Path, default=DEFAULT_REFERENCE)
    args = parser.parse_args()
    build(args.source, args.output, args.summary, args.reference)


if __name__ == "__main__":
    main()
