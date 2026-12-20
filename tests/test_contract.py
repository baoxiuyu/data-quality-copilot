"""Tests for data contracts, acceptance gates and their CLI integration."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from data_quality_copilot.contract import (  # noqa: E402
    add_cli_gate,
    default_contract,
    evaluate_gates,
    gate_summary,
    load_contract,
    validate_contract,
)


class TestContractValidation(unittest.TestCase):
    def test_default_contract_disables_gates(self) -> None:
        contract = default_contract()
        self.assertEqual(contract["default_mode"], "auto")
        self.assertTrue(all(value is None for value in contract["gates"].values()))

    def test_load_project_contracts(self) -> None:
        shipment = load_contract(ROOT / "contracts" / "shipment_contract.json")
        self.assertEqual(shipment["name"], "shipment-delivery-standard")
        self.assertEqual(shipment["gates"]["min_clean_quality"], 90)
        self.assertEqual(shipment["partial"]["min_fields"], 5)
        scms = load_contract(ROOT / "contracts" / "scms_contract.json")
        self.assertEqual(scms["gates"]["min_clean_rows"], 1000)

    def test_rejects_unsafe_or_unknown_values(self) -> None:
        with self.assertRaises(ValueError):
            validate_contract({**default_contract(), "default_mode": "all"})
        with self.assertRaises(ValueError):
            validate_contract({**default_contract(), "gates": {"max_quarantine_rate": 1.5}})
        with self.assertRaises(ValueError):
            validate_contract({**default_contract(), "partial": {"min_fields": 0, "require_core_fields": True}})
        with self.assertRaises(ValueError):
            validate_contract({**default_contract(), "unknown": 1})
        with self.assertRaises(ValueError):
            validate_contract({**default_contract(), "gates": {"min_clean_quality": True}})

    def test_load_raises_for_missing_and_bad_json(self) -> None:
        with self.assertRaises(FileNotFoundError):
            load_contract(ROOT / "contracts" / "does-not-exist.json")
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not-json", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_contract(bad)


class TestGateEvaluation(unittest.TestCase):
    def test_shipment_and_partial_gates(self) -> None:
        contract = load_contract(ROOT / "contracts" / "shipment_contract.json")
        items = evaluate_gates(
            contract,
            mode="shipment",
            quality_score=100.0,
            rows_in=740,
            clean_rows=617,
            quarantined=103,
        )
        self.assertEqual(len(items), 3)
        self.assertTrue(all(item["passed"] for item in items))
        self.assertTrue(gate_summary(items)["passed"])

        failed = evaluate_gates(
            contract,
            mode="partial",
            quality_score=89.0,
            rows_in=100,
            clean_rows=0,
            quarantined=50,
        )
        self.assertFalse(gate_summary(failed)["passed"])
        by_id = {item["id"]: item for item in failed}
        self.assertFalse(by_id["min_clean_quality"]["passed"])
        self.assertFalse(by_id["max_quarantine_rate"]["passed"])
        self.assertFalse(by_id["min_clean_rows"]["passed"])

    def test_generic_uses_hygiene_only(self) -> None:
        contract = load_contract(ROOT / "contracts" / "shipment_contract.json")
        items = evaluate_gates(contract, mode="generic", hygiene_score=90.3)
        self.assertEqual([item["id"] for item in items], ["min_generic_hygiene"])
        self.assertTrue(items[0]["passed"])
        failed = evaluate_gates(contract, mode="generic", hygiene_score=79.9)
        self.assertFalse(failed[0]["passed"])

    def test_cli_fail_under_is_an_extra_gate(self) -> None:
        items = evaluate_gates(
            load_contract(ROOT / "contracts" / "scms_contract.json"),
            mode="shipment",
            quality_score=84.5,
            rows_in=4920,
            clean_rows=1809,
            quarantined=3111,
        )
        self.assertTrue(gate_summary(items)["passed"])
        failed = add_cli_gate(items, 90.0, 84.5)
        self.assertFalse(gate_summary(failed)["passed"])
        self.assertEqual(failed[-1]["id"], "cli_fail_under")


class TestContractCli(unittest.TestCase):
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

    def test_contract_pass_writes_gates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outdir = Path(tmp) / "out"
            result = self._run(
                ROOT / "data" / "shipments_raw.csv",
                outdir,
                "--contract",
                str(ROOT / "contracts" / "shipment_contract.json"),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("acceptance: PASS", result.stdout)
            profile = json.loads((outdir / "quality_report.json").read_text(encoding="utf-8"))
            self.assertEqual(profile["contract"]["name"], "shipment-delivery-standard")
            self.assertTrue(profile["gates"]["passed"])
            self.assertIn("验收契约", (outdir / "report_zh.html").read_text(encoding="utf-8"))

    def test_contract_fail_still_writes_reports_and_returns_3(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            contract_path = Path(tmp) / "strict.json"
            contract_path.write_text(
                json.dumps(
                    {
                        "name": "strict",
                        "version": "1.0",
                        "description": "quality floor above sample",
                        "gates": {"min_clean_quality": 99.99},
                    }
                ),
                encoding="utf-8",
            )
            outdir = Path(tmp) / "out"
            result = self._run(
                ROOT / "data" / "shipments_partial_demo.csv",
                outdir,
                "--mode",
                "partial",
                "--contract",
                str(contract_path),
            )
            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertIn("acceptance: FAIL", result.stdout)
            self.assertTrue((outdir / "report_zh.html").exists())
            self.assertTrue((outdir / "report_zh.md").exists())
            profile = json.loads((outdir / "partial_quality_report.json").read_text(encoding="utf-8"))
            self.assertFalse(profile["gates"]["passed"])

    def test_contract_can_set_default_mode_generic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            contract_path = Path(tmp) / "generic.json"
            contract_path.write_text(
                json.dumps({"default_mode": "generic"}),
                encoding="utf-8",
            )
            outdir = Path(tmp) / "out"
            result = self._run(
                ROOT / "data" / "shipments_raw.csv",
                outdir,
                "--contract",
                str(contract_path),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("mode: generic", result.stdout)
            self.assertTrue((outdir / "generic_profile.json").exists())

    def test_generic_rejects_column_map(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outdir = Path(tmp) / "out"
            result = self._run(
                ROOT / "data" / "shipments_raw.csv",
                outdir,
                "--mode",
                "generic",
                "--column-map",
                str(ROOT / "contracts" / "shipment_contract.json"),
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("--column-map", result.stderr)


if __name__ == "__main__":
    unittest.main()
