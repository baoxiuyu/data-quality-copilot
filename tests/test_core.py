"""Unit and integration tests for data-quality-copilot.

Run with:
    PYTHONPATH=src python -m unittest discover -s tests -v
"""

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
DATA = ROOT / "data" / "shipments_raw.csv"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from data_quality_copilot.cleaning import (  # noqa: E402
    canonicalize_country,
    canonicalize_status,
    canonicalize_vendor_name,
    clean_shipments,
    parse_mixed_date,
    parse_numeric,
)
from data_quality_copilot.narrative import (  # noqa: E402
    extract_json,
    validate_narrative,
)
from data_quality_copilot.quality import assess_quality  # noqa: E402
from data_quality_copilot.reference import extend_reference  # noqa: E402


class TestCleaningPrimitives(unittest.TestCase):
    def test_parse_mixed_date_supported_formats(self) -> None:
        expected = pd.Timestamp("2025-02-05")
        for raw in ("2025-02-05", "05/02/2025", "05 Feb 2025", "Feb 05, 2025", "2025/02/05"):
            with self.subTest(raw=raw):
                self.assertEqual(parse_mixed_date(raw), expected)

    def test_parse_mixed_date_returns_nat_for_garbage(self) -> None:
        self.assertTrue(pd.isna(parse_mixed_date("not-a-date")))
        self.assertTrue(pd.isna(parse_mixed_date("")))

    def test_parse_numeric_currency_units_and_accounting_negative(self) -> None:
        values = parse_numeric(pd.Series(["$1,234.50", "12 kg", "(50)", "−3.5", "n/a"]))
        self.assertEqual(values.iloc[0], 1234.50)
        self.assertEqual(values.iloc[1], 12.0)
        self.assertEqual(values.iloc[2], -50.0)
        self.assertEqual(values.iloc[3], -3.5)
        self.assertTrue(pd.isna(values.iloc[4]))

    def test_alias_canonicalisation(self) -> None:
        self.assertEqual(canonicalize_country("USA"), "United States")
        self.assertEqual(canonicalize_country("Hong Kong SAR"), "Hong Kong")
        self.assertEqual(canonicalize_status("delivered"), "Delivered")
        self.assertEqual(canonicalize_status("IN TRANSIT"), "In Transit")
        self.assertEqual(
            canonicalize_vendor_name("GLOBAL FREIGHT CO."), "Global Freight Co."
        )
        self.assertIsNone(canonicalize_country("Atlantis"))

    def test_extend_reference_affects_canonicalisers(self) -> None:
        extend_reference(
            countries=["Testland"],
            vendors={"TST-001": "Test Freight Co."},
        )
        self.assertEqual(canonicalize_country("testland"), "Testland")
        self.assertEqual(canonicalize_vendor_name("Test Freight Co."), "Test Freight Co.")


class TestCleaningPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.raw = pd.read_csv(DATA, dtype=str, keep_default_na=False)
        cls.result = clean_shipments(cls.raw)

    def test_clean_frame_has_no_duplicate_shipment_ids(self) -> None:
        self.assertFalse(self.result.clean["shipment_id"].duplicated().any())
        self.assertEqual(len(self.result.clean), 617)
        self.assertEqual(len(self.result.quarantine), 103)

    def test_clean_quality_reaches_full_marks(self) -> None:
        score = assess_quality(self.result.clean)
        self.assertEqual(score["overall"], 100.0)
        self.assertEqual(score["rule_failures"]["duplicate_shipment_id_rows"], 0)
        self.assertEqual(score["rule_failures"]["missing_required_rows"], 0)

    def test_raw_quality_score_is_reproducible(self) -> None:
        score = assess_quality(self.raw)
        self.assertEqual(score["overall"], 96.1)
        self.assertEqual(score["rule_failures"]["duplicate_shipment_id_rows"], 40)

    def test_quarantine_rows_carry_reasons(self) -> None:
        self.assertIn("quarantine_reasons", self.result.quarantine.columns)
        self.assertTrue(
            self.result.quarantine["quarantine_reasons"].map(
                lambda reasons: (
                    isinstance(reasons, list) and len(reasons) > 0
                ) or (isinstance(reasons, str) and bool(reasons.strip()))
            ).all()
        )


class TestNarrativeUtilities(unittest.TestCase):
    def test_extract_json_from_fenced_reply(self) -> None:
        text = 'Here is the result:\n```json\n{"executive_summary":"ok"}\n```\nDone.'
        self.assertEqual(extract_json(text)["executive_summary"], "ok")

    def test_extract_json_rejects_empty_or_non_object(self) -> None:
        with self.assertRaises(ValueError):
            extract_json("")
        with self.assertRaises(ValueError):
            extract_json("```json\n[1, 2, 3]\n```")
        with self.assertRaises(ValueError):
            extract_json("no json here")

    def test_validate_narrative_normalises_severity_default(self) -> None:
        payload = {
            "executive_summary": "  a short summary  ",
            "analysis": [" one ", "two"],
            "key_findings": [{"title": "t", "detail": "d"}],
            "recommendations": [{"title": "t", "detail": "d"}],
        }
        clean = validate_narrative(payload)
        self.assertEqual(clean["executive_summary"], "a short summary")
        self.assertEqual(clean["key_findings"][0]["severity"], "info")

    def test_validate_narrative_rejects_bad_severity(self) -> None:
        payload = {
            "executive_summary": "a",
            "analysis": ["b"],
            "key_findings": [{"title": "t", "detail": "d", "severity": "critical"}],
            "recommendations": [{"title": "t", "detail": "d"}],
        }
        with self.assertRaises(ValueError):
            validate_narrative(payload)


class TestCliEndToEnd(unittest.TestCase):
    def test_cli_generates_all_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outdir = Path(tmp) / "out"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(SRC)
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "data_quality_copilot",
                    "-i",
                    str(DATA),
                    "-o",
                    str(outdir),
                    "--llm",
                    "offline",
                ],
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            for name in (
                "cleaned_shipments.csv",
                "quarantine_shipments.csv",
                "cleaning_log.json",
                "quality_report.json",
                "report_zh.html",
                "report_zh.md",
            ):
                self.assertTrue((outdir / name).exists(), name)
            report = json.loads((outdir / "quality_report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["meta"]["llm"]["mode"], "offline")
            self.assertEqual(report["quality"]["clean"]["overall"], 100.0)
            self.assertIn("运单数据质量与运营分析报告", (outdir / "report_zh.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
