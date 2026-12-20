"""Tests for partial shipment mode, column mapping and the new readers."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from data_quality_copilot.io_utils import read_table_flexible  # noqa: E402
from data_quality_copilot.mapping import (  # noqa: E402
    apply_column_mapping,
    infer_column_mapping,
    normalize_column_mapping,
    should_use_partial,
)
from data_quality_copilot.partial import (  # noqa: E402
    analyze_partial_shipments,
    assess_partial_quality,
)


def _partial_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "shipment_id": ["S1", "S2", "S3", "S1"],
            "order_date": ["2025-01-01", "2025-01-02", "bad-date", "2025-01-01"],
            "ship_date": ["2025-01-02", "2025-01-11", "2025-01-04", "2025-01-02"],
            "promised_date": ["2025-01-06", "2025-01-08", "2025-01-07", "2025-01-06"],
            "delivery_date": ["2025-01-05", "", "2025-01-06", "2025-01-05"],
            "status": ["Delivered", "In Transit", "Delivered", "Delivered"],
            "customer_id": ["C1", "C2", "C3", "C1"],
        }
    )


class TestAliasMapping(unittest.TestCase):
    def test_infer_aliases_and_auto_threshold(self) -> None:
        columns = ["Shipment ID", "Order Date", "Vendor Name", "Origin Country", "Weight (kg)", "Mystery"]
        mapping = infer_column_mapping(columns)
        self.assertEqual(
            mapping,
            {
                "Shipment ID": "shipment_id",
                "Order Date": "order_date",
                "Vendor Name": "vendor_name",
                "Origin Country": "origin_country",
                "Weight (kg)": "weight_kg",
            },
        )
        self.assertTrue(should_use_partial(list(mapping.values())))
        self.assertFalse(should_use_partial(["shipment_id", "order_date", "ship_date", "status"]))

    def test_apply_rejects_collisions_and_unknown_targets(self) -> None:
        frame = pd.DataFrame({"A": ["1"], "shipment_id": ["2"]})
        with self.assertRaises(ValueError):
            apply_column_mapping(frame, {"A": "shipment_id"})
        with self.assertRaises(ValueError):
            normalize_column_mapping({"A": "shipment_id", "B": "shipment_id"})
        with self.assertRaises(ValueError):
            normalize_column_mapping({"A": "not_a_field"})
        with self.assertRaises(ValueError):
            apply_column_mapping(frame, {"missing_source": "order_date"})


class TestPartialAnalysis(unittest.TestCase):
    def test_quality_omits_consistency_when_no_check_applies(self) -> None:
        frame = pd.DataFrame(
            {
                "shipment_id": ["S1"],
                "order_date": ["2025-01-01"],
            }
        )
        quality = assess_partial_quality(frame, ["shipment_id", "order_date"], "raw")
        self.assertIsNone(quality["consistency"])
        self.assertNotIn("consistency", quality["weights_used"])
        self.assertAlmostEqual(sum(quality["weights_used"].values()), 1.0)
        self.assertIn("consistency", quality["components_unavailable"])

        invalid = pd.DataFrame({"shipment_id": ["S1"], "order_date": ["not-a-date"]})
        bad_quality = assess_partial_quality(invalid, ["shipment_id", "order_date"], "raw")
        self.assertLess(bad_quality["validity"], 1.0)
        self.assertEqual(bad_quality["rule_failures"]["invalid_date_rows"], 1)

    def test_analyze_partial_keeps_only_present_fields(self) -> None:
        result = analyze_partial_shipments(_partial_frame())
        self.assertEqual(result.log["exact_duplicates_removed"], 1)
        self.assertEqual(result.quarantine.shape[0], 1)
        self.assertEqual(result.clean.shape[0], 2)
        self.assertNotIn("vendor_name", result.clean.columns)
        self.assertNotIn("vendor_name", result.available_fields)
        self.assertIn("vendor_name", result.missing_fields)
        self.assertIn("total_cost_usd", result.business["missing_inputs"])
        self.assertEqual(result.business["on_time_shipments"], 1)
        self.assertAlmostEqual(result.business["on_time_rate"], 1.0)
        self.assertEqual(
            sorted(result.log["fields_present"]),
            sorted(["shipment_id", "order_date", "ship_date", "promised_date", "delivery_date", "status", "customer_id"]),
        )
        self.assertIn("quarantine_reasons", result.quarantine.columns)
        self.assertIn("invalid_date:order_date", result.quarantine.iloc[0]["quarantine_reasons"])

    def test_partial_requires_enough_fields(self) -> None:
        with self.assertRaises(ValueError):
            analyze_partial_shipments(
                pd.DataFrame({"shipment_id": ["S1"], "order_date": ["2025-01-01"], "status": ["Delivered"]})
            )


class TestReaders(unittest.TestCase):
    def test_whitespace_and_no_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "space.txt"
            path.write_text("shipment_id order_date status\nS1 2025-01-01 Delivered\nS2 2025-01-02 Delivered\n", encoding="utf-8")
            frame, _, delimiter, _ = read_table_flexible(path)
            self.assertEqual(delimiter, r"\s+")
            self.assertEqual(list(frame.columns), ["shipment_id", "order_date", "status"])

            headerless = Path(tmp) / "no_header.csv"
            headerless.write_text("S1,2025-01-01,Delivered\n", encoding="utf-8")
            frame, _, _, _ = read_table_flexible(headerless, no_header=True)
            self.assertEqual(list(frame.columns), ["col_1", "col_2", "col_3"])

    def test_xlsx_sheet_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "book.xlsx"
            with pd.ExcelWriter(path, engine="openpyxl") as writer:
                pd.DataFrame({"x": ["1"], "y": ["2"]}).to_excel(writer, sheet_name="Other", index=False)
                pd.DataFrame({"a": ["1"], "b": ["2"]}).to_excel(writer, sheet_name="Orders", index=False)
            frame, encoding, delimiter, sheet = read_table_flexible(path, sheet="Orders")
            self.assertEqual(list(frame.columns), ["a", "b"])
            self.assertEqual(delimiter, "xlsx")
            self.assertEqual(encoding, "")
            self.assertEqual(sheet, "Orders")


class TestPartialCli(unittest.TestCase):
    def _run(self, input_path: Path, outdir: Path, *extra: str) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC)
        env["PYTHONIOENCODING"] = "utf-8"
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "data_quality_copilot",
                "-i",
                str(input_path),
                "-o",
                str(outdir),
                *extra,
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_auto_alias_mode_writes_partial_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "shipments.csv"
            pd.DataFrame(
                {
                    "Shipment ID": ["S1", "S2"],
                    "Order Date": ["2025-01-01", "2025-01-10"],
                    "Ship Date": ["2025-01-02", "2025-01-11"],
                    "Promised Date": ["2025-01-06", "2025-01-15"],
                    "Delivery Date": ["2025-01-05", ""],
                    "Status": ["Delivered", "In Transit"],
                    "Customer ID": ["C1", "C2"],
                }
            ).to_csv(input_path, index=False)
            outdir = Path(tmp) / "out"
            result = self._run(input_path, outdir, "--dataset-note", "unit-test")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("mode: partial", result.stdout)
            for name in (
                "cleaned_partial_shipments.csv",
                "quarantine_partial_shipments.csv",
                "partial_cleaning_log.json",
                "partial_quality_report.json",
                "report_zh.html",
                "report_zh.md",
            ):
                self.assertTrue((outdir / name).exists(), name)
            self.assertFalse((outdir / "quality_report.json").exists())
            profile = json.loads((outdir / "partial_quality_report.json").read_text(encoding="utf-8"))
            self.assertEqual(profile["mapping"]["applied"]["Shipment ID"], "shipment_id")
            self.assertEqual(profile["dataset"]["note"], "unit-test")
            self.assertTrue(profile["dataset"]["encoding"])
            self.assertIn("部分字段运单分析报告", (outdir / "report_zh.md").read_text(encoding="utf-8"))

    def test_column_map_file_and_fail_under(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "weird.csv"
            input_path.write_text(
                "sid,od,sd,pd,dd,st,cust\n"
                "S1,2025-01-01,2025-01-02,2025-01-06,2025-01-05,Delivered,C1\n"
                "S2,2025-01-10,2025-01-11,2025-01-15,,In Transit,\n",
                encoding="utf-8",
            )
            map_path = Path(tmp) / "map.json"
            map_path.write_text(
                json.dumps(
                    {
                        "sid": "shipment_id",
                        "od": "order_date",
                        "sd": "ship_date",
                        "pd": "promised_date",
                        "dd": "delivery_date",
                        "st": "status",
                        "cust": "customer_id",
                    }
                ),
                encoding="utf-8",
            )
            outdir = Path(tmp) / "out"
            result = self._run(
                input_path, outdir, "--mode", "partial", "--column-map", str(map_path), "--fail-under", "100"
            )
            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertIn("验收契约未通过", result.stderr)
            self.assertIn("质量分下限", result.stderr)
            profile = json.loads((outdir / "partial_quality_report.json").read_text(encoding="utf-8"))
            self.assertEqual(profile["mapping"]["mode"], "file")
            self.assertIn("sid", profile["mapping"]["applied"])
            self.assertTrue((outdir / "report_zh.md").exists())

    def test_partial_forced_below_threshold_and_auto_generic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "small.csv"
            input_path.write_text(
                "shipment_id,order_date,ship_date,status,note\nS1,2025-01-01,2025-01-02,Delivered,x\n",
                encoding="utf-8",
            )
            outdir = Path(tmp) / "out"
            forced = self._run(input_path, outdir, "--mode", "partial")
            self.assertEqual(forced.returncode, 2)
            self.assertIn("至少需要 5", forced.stderr)
            auto = self._run(input_path, outdir, "--mode", "auto")
            self.assertEqual(auto.returncode, 0, auto.stderr)
            self.assertIn("mode: generic", auto.stdout)

    def test_generic_xlsx_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "book.xlsx"
            with pd.ExcelWriter(input_path, engine="openpyxl") as writer:
                pd.DataFrame({"x": ["1"]}).to_excel(writer, sheet_name="Other", index=False)
                pd.DataFrame({"a": ["1", "2"], "b": ["x", "y"]}).to_excel(writer, sheet_name="Orders", index=False)
            outdir = Path(tmp) / "out"
            result = self._run(input_path, outdir, "--mode", "generic", "--sheet", "Orders")
            self.assertEqual(result.returncode, 0, result.stderr)
            profile = json.loads((outdir / "generic_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(profile["dataset"]["sheet"], "Orders")
            self.assertEqual(profile["summary"]["columns"], 2)


if __name__ == "__main__":
    unittest.main()
