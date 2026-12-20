"""Tests for the schema-free CSV profiler and automatic mode dispatch."""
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

from data_quality_copilot.generic import (  # noqa: E402
    clean_generic_frame,
    profile_generic,
)
from data_quality_copilot.io_utils import read_csv_flexible  # noqa: E402


class TestGenericProfiler(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = pd.DataFrame(
            {
                "order_id": ["A-1", "A-2", "A-3", "A-2", "A-4"],
                "amount": ["$1,200.50", "300", "not-a-number", "300", "(45)"],
                "order_date": ["2025-01-01", "02/02/2025", "not-a-date", "02/02/2025", "2025-04-01"],
                "status": ["paid", "paid", "paid", "paid", "paid"],
                "note": ["", "NA", "ok", "NA", "ok"],
            }
        )
        self.profile = profile_generic(self.raw, "arbitrary_orders.csv")

    def test_summary_metrics(self) -> None:
        summary = self.profile["summary"]
        self.assertEqual(summary["rows"], 5)
        self.assertEqual(summary["columns"], 5)
        self.assertEqual(summary["missing_cells"], 3)
        self.assertEqual(summary["rows_with_missing"], 3)
        self.assertEqual(summary["duplicate_rows"], 1)
        self.assertEqual(summary["rows_after_dedupe"], 4)
        self.assertGreater(summary["hygiene_score"], 0)
        self.assertLessEqual(summary["hygiene_score"], 100)

    def test_type_inference_and_column_evidence(self) -> None:
        columns = {col["name"]: col for col in self.profile["columns"]}
        self.assertEqual(columns["amount"]["inferred_type"], "numeric")
        self.assertEqual(columns["amount"]["stats"]["valid"], 4)
        self.assertEqual(columns["amount"]["stats"]["invalid"], 1)
        self.assertEqual(columns["order_date"]["inferred_type"], "date")
        self.assertEqual(columns["order_date"]["date"]["valid"], 4)
        self.assertEqual(columns["order_date"]["date"]["invalid"], 1)
        self.assertIn("constant", columns["status"]["flags"])
        self.assertIn("mostly_missing", columns["note"]["flags"])
        self.assertIn("not-a-number", columns["amount"]["invalid_examples"])
        self.assertEqual(columns["status"]["top_values"][0], {"value": "paid", "count": 5})

    def test_issues_include_duplicate_and_invalid_values(self) -> None:
        titles = " ".join(issue["title"] for issue in self.profile["issues"])
        self.assertIn("完全重复", titles)
        self.assertIn("非数值内容", titles)
        self.assertIn("无法解析的日期", titles)

    def test_safe_generic_clean_does_not_fill_or_coerce(self) -> None:
        cleaned, log = clean_generic_frame(self.raw)
        self.assertEqual(len(cleaned), 4)
        self.assertEqual(log["exact_duplicates_removed"], 1)
        self.assertEqual(cleaned.loc[0, "amount"], "$1,200.50")
        self.assertEqual(cleaned.loc[0, "note"], "")
        self.assertEqual(cleaned.loc[1, "amount"], "300")
        self.assertEqual(cleaned.loc[3, "amount"], "(45)")


class TestFlexibleCsvReader(unittest.TestCase):
    def test_detects_gbk_and_semicolon_delimiter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "中文分号.csv"
            path.write_bytes("姓名;城市\n张三;北京\n李四;上海\n".encode("gb18030"))
            frame, encoding, delimiter = read_csv_flexible(path)
            self.assertEqual(encoding, "gb18030")
            self.assertEqual(delimiter, ";")
            self.assertEqual(list(frame.columns), ["姓名", "城市"])
            self.assertEqual(len(frame), 2)


class TestGenericCli(unittest.TestCase):
    def _run(self, csv_text: str, *extra: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "arbitrary.csv"
            input_path.write_text(csv_text, encoding="utf-8")
            outdir = Path(tmp) / "out"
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

    def test_auto_mode_profiles_unknown_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "arbitrary.csv"
            input_path.write_text(
                "order_id,amount,order_date\nA1,$10,2025-01-01\nA2,$20,not-a-date\n",
                encoding="utf-8",
            )
            outdir = Path(tmp) / "out"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(SRC)
            env["PYTHONIOENCODING"] = "utf-8"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "data_quality_copilot",
                    "-i",
                    str(input_path),
                    "-o",
                    str(outdir),
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("mode: generic", result.stdout)
            for name in (
                "generic_profile.json",
                "generic_cleaning_log.json",
                "cleaned_generic.csv",
                "report_zh.html",
                "report_zh.md",
            ):
                self.assertTrue((outdir / name).exists(), name)
            self.assertFalse((outdir / "quality_report.json").exists())
            report = json.loads((outdir / "generic_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(report["meta"]["mode"], "generic")
            self.assertEqual(report["summary"]["rows"], 2)
            self.assertIn("通用 CSV 数据体检报告", (outdir / "report_zh.md").read_text(encoding="utf-8"))

    def test_forced_shipment_mode_rejects_arbitrary_schema(self) -> None:
        result = self._run("a,b\n1,2\n", "--mode", "shipment")
        self.assertEqual(result.returncode, 2)
        self.assertIn("运单模式缺少必填列", result.stderr)

    def test_forced_generic_mode_on_shipment_like_columns(self) -> None:
        result = self._run(
            "shipment_id,amount\nS1,10\nS2,20\n",
            "--mode",
            "generic",
            "--dataset-note",
            "unit-test",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mode: generic", result.stdout)
        self.assertNotIn("mode: shipment", result.stdout)


if __name__ == "__main__":
    unittest.main()
