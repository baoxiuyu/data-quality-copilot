"""Tests for the multiplex transport-network validator."""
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

from data_quality_copilot.network import (  # noqa: E402
    analyze_network,
    discover_network_files,
    load_network_profile,
)
from data_quality_copilot.network_reporting import (  # noqa: E402
    render_network_html,
    render_network_markdown,
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _make_network(root: Path, *, self_loop: bool = False, missing_disr_file: bool = False) -> None:
    _write(
        root / "demo_nodes.txt",
        "nodeID nodeLabel nodeLat nodeLong\n"
        "1 A 51.50 -0.10\n"
        "2 B 51.52 -0.08\n"
        "3 C 51.54 -0.06\n",
    )
    _write(root / "demo_layers.txt", "layerID layerLabel\n1 Red\n2 Blue\n")
    _write(root / "demo_raw.edges", "line1 A B\nline2 B C\n")
    _write(root / "demo_multiplex.edges", "1 1 2 1\n2 2 3 1\n")
    second_a, second_b = ("C", "C") if self_loop else ("B", "C")
    _write(
        root / "demo_disruptions_summary.txt",
        "#DISRUP_ID LAYER STATION_A STATION_B FREQUENCY% DAMAGED_NODES%\n"
        f"DISR1 line1 A B 1.0 2.0\n"
        f"DISR2 line2 {second_a} {second_b} 3.0 4.0\n",
    )
    _write(root / "Disruptions" / "demo_multiplex_DISR1.edges", "1 1 2 1\n")
    if not missing_disr_file:
        _write(root / "Disruptions" / "demo_multiplex_DISR2.edges", "2 2 3 1\n")


def _profile_path(root: Path) -> Path:
    payload = {
        "name": "test-network",
        "version": "1.0",
        "description": "synthetic fixture",
        "expected_raw_lines": ["line1", "line2"],
        "expected_node_count": 3,
        "expected_raw_edge_count": 2,
        "expected_aggregated_layer_count": 2,
        "expected_multiplex_edge_count": 2,
        "expected_disruption_count": 2,
        "lat_range": [51.0, 52.0],
        "lon_range": [-1.0, 0.0],
    }
    path = root / "profile.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class TestNetworkAnalysis(unittest.TestCase):
    def test_clean_synthetic_dataset_passes_with_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_network(root)
            result = analyze_network(root, profile=load_network_profile(_profile_path(root)), note="fixture")
            summary = result["summary"]
            self.assertEqual(summary["nodes"], 3)
            self.assertEqual(summary["raw_edges"], 2)
            self.assertEqual(summary["raw_lines"], 2)
            self.assertEqual(summary["aggregated_layers"], 2)
            self.assertEqual(summary["multiplex_edges"], 2)
            self.assertEqual(summary["disruptions"], 2)
            self.assertEqual(summary["disruption_files"], 2)
            self.assertEqual(summary["disruption_edges"], 2)
            self.assertEqual(summary["quality_score"], 100.0)
            self.assertEqual(summary["issue_counts"], {"error": 0, "warning": 0, "info": 0})
            self.assertEqual(summary["missing_files"], [])
            self.assertEqual(summary["checks"]["fail"], 0)
            self.assertEqual(result["network_profile"]["name"], "test-network")

    def test_self_loop_is_a_single_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_network(root, self_loop=True)
            result = analyze_network(root)
            summary = result["summary"]
            self.assertEqual(summary["issue_counts"], {"error": 0, "warning": 1, "info": 0})
            self.assertEqual(summary["quality_score"], 98.0)
            codes = [issue["code"] for issue in result["issues"]]
            self.assertIn("DISR_SUMMARY_SELF_LOOP", codes)

    def test_missing_disruption_file_and_unknown_node_are_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_network(root, missing_disr_file=True)
            multiplex = root / "demo_multiplex.edges"
            multiplex.write_text("1 1 99 1\n2 2 3 1\n", encoding="utf-8")
            result = analyze_network(root)
            summary = result["summary"]
            codes = {issue["code"] for issue in result["issues"]}
            self.assertGreaterEqual(summary["issue_counts"]["error"], 2)
            self.assertIn("DISR_FILE_MISSING", codes)
            self.assertIn("MUX_NODE_UNKNOWN", codes)
            self.assertLess(summary["quality_score"], 98.0)
            self.assertGreaterEqual(summary["checks"]["fail"], 1)

    def test_report_renderers_include_gate_and_issue_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_network(root)
            result = analyze_network(root)
            html = render_network_html(result)
            markdown = render_network_markdown(result)
            self.assertIn("多层交通网络数据体检报告", html)
            self.assertIn("检查项", html)
            self.assertIn("多层交通网络数据体检报告", markdown)
            self.assertIn("network", markdown.lower())

    def test_cli_network_mode_writes_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "dataset"
            outdir = Path(tmp) / "out"
            _make_network(root)
            env = os.environ.copy()
            env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
            env["PYTHONIOENCODING"] = "utf-8"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "data_quality_copilot",
                    "-i",
                    str(root),
                    "-o",
                    str(outdir),
                    "--mode",
                    "network",
                    "--contract",
                    str(ROOT / "contracts" / "network_contract.json"),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                cwd=str(ROOT),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertTrue((outdir / "network_profile.json").exists())
            self.assertTrue((outdir / "report_zh.html").exists())
            profile = json.loads((outdir / "network_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(profile["meta"]["mode"], "network")
            self.assertEqual(profile["summary"]["quality_score"], 100.0)
            self.assertTrue(profile["gates"]["passed"])
            report = (outdir / "report_zh.html").read_text(encoding="utf-8")
            self.assertIn("验收契约", report)
            self.assertIn("PASS", report)


if __name__ == "__main__":
    unittest.main()
