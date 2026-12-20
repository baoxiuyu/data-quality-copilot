"""Tests for the schema-driven generic graph validator."""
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

from data_quality_copilot.graph import (  # noqa: E402
    analyze_graph,
    load_graph_profile,
    validate_graph_profile,
)
from data_quality_copilot.graph_reporting import render_graph_html, render_graph_markdown  # noqa: E402


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _graph_profile(*, directed: bool = True, allow_self_loops: bool = False, with_attributes: bool = False) -> dict:
    edges = {
        "name": "follows",
        "path": "edges.txt",
        "delimiter": "whitespace",
        "encoding": "auto",
        "no_header": True,
        "columns": ["source", "target"],
        "source_column": "source",
        "target_column": "target",
    }
    if with_attributes:
        edges["columns"] = ["source", "target", "weight", "layer"]
        edges["weight_column"] = "weight"
        edges["layer_column"] = "layer"
        edges["allowed_layers"] = ["A", "B"]
    return {
        "layout": "table-graph",
        "name": "synthetic-graph",
        "version": "1.0",
        "description": "unit-test fixture",
        "directed": directed,
        "allow_self_loops": allow_self_loops,
        "nodes": {
            "path": "nodes.txt",
            "delimiter": "whitespace",
            "encoding": "auto",
            "no_header": True,
            "columns": ["id", "label", "lat", "lon"],
            "id_column": "id",
            "label_column": "label",
            "latitude_column": "lat",
            "longitude_column": "lon",
            "latitude_range": [0, 10],
            "longitude_range": [-10, 0],
        },
        "edges": [edges],
        "expectations": {"node_count": 3, "edge_count": 2, "edge_counts": {"follows": 2}},
    }


def _write_fixture(root: Path, edges_text: str, *, with_attributes: bool = False) -> dict:
    _write(
        root / "nodes.txt",
        "1 Alice 1.0 -1.0\n"
        "2 Bob 2.0 -2.0\n"
        "3 Carol 3.0 -3.0\n",
    )
    _write(root / "edges.txt", edges_text)
    return _graph_profile(with_attributes=with_attributes)


class TestGraphValidation(unittest.TestCase):
    def test_clean_graph_passes_with_profile_expectations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = _write_fixture(root, "1 2\n2 3\n")
            result = analyze_graph(root, profile)
            summary = result["summary"]
            self.assertEqual(summary["nodes"], 3)
            self.assertEqual(summary["edges"], 2)
            self.assertEqual(summary["quality_score"], 100.0)
            self.assertEqual(summary["issue_counts"], {"error": 0, "warning": 0, "info": 0})
            self.assertEqual(summary["checks"]["fail"], 0)
            self.assertEqual({c["id"]: c["status"] for c in result["checks"] if c["id"] in ("weights", "layers")},
                             {"weights": "skip", "layers": "skip"})

    def test_duplicate_self_loop_and_unknown_endpoint_are_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = _write_fixture(root, "1 2\n1 2\n1 1\n1 9\n")
            result = analyze_graph(root, profile)
            codes = {item["code"] for item in result["issues"] if item["severity"] == "error"}
            self.assertIn("EDGE_DUPLICATE", codes)
            self.assertIn("SELF_LOOP_NOT_ALLOWED", codes)
            self.assertIn("EDGE_UNKNOWN_NODE", codes)
            self.assertIn("COUNT_MISMATCH_EDGE", codes)
            self.assertLess(result["summary"]["quality_score"], 100.0)

    def test_undirected_graph_counts_reversed_pair_as_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "nodes.txt", "1 Alice 1.0 -1.0\n2 Bob 2.0 -2.0\n3 Carol 3.0 -3.0\n")
            _write(root / "edges.txt", "1 2\n2 1\n2 3\n")
            profile = _graph_profile(directed=False)
            profile["expectations"] = {}
            result = analyze_graph(root, profile)
            self.assertEqual(result["edges"][0]["duplicates"], 1)
            self.assertEqual(result["summary"]["duplicate_edges"], 1)
            self.assertEqual(result["summary"]["quality_score"], 92.0)

    def test_weights_layers_and_allowed_self_loops(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "nodes.txt", "1 Alice 1.0 -1.0\n2 Bob 2.0 -2.0\n3 Carol 3.0 -3.0\n")
            _write(
                root / "edges.txt",
                "1 2 1 A\n"
                "2 1 0 B\n"
                "1 1 abc C\n"
                "2 3 -1 A\n",
            )
            profile = _graph_profile(allow_self_loops=True, with_attributes=True)
            profile["expectations"] = {}
            result = analyze_graph(root, profile)
            codes = {item["code"] for item in result["issues"]}
            self.assertIn("SELF_LOOPS_ALLOWED", codes)
            self.assertIn("EDGE_WEIGHT_INVALID", codes)
            self.assertIn("EDGE_WEIGHT_NEGATIVE", codes)
            self.assertIn("EDGE_WEIGHT_ZERO", codes)
            self.assertIn("EDGE_LAYER_UNKNOWN", codes)
            self.assertEqual(result["summary"]["self_loops"], 1)
            self.assertEqual(result["summary"]["issue_counts"]["error"], 3)
            self.assertEqual(result["summary"]["issue_counts"]["warning"], 1)
            self.assertEqual(result["summary"]["quality_score"], 74.0)

    def test_profile_validation_rejects_unknown_keys_and_missing_no_header_columns(self) -> None:
        profile = _graph_profile()
        profile["typo"] = 1
        with self.assertRaises(ValueError):
            validate_graph_profile(profile)
        broken = _graph_profile()
        del broken["nodes"]["columns"]
        with self.assertRaises(ValueError):
            validate_graph_profile(broken)

    def test_renderers_include_core_sections(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = _write_fixture(root, "1 2\n2 3\n")
            result = analyze_graph(root, profile)
            result["gates"] = {"passed": True, "items": []}
            html = render_graph_html(result)
            md = render_graph_markdown(result)
            self.assertIn("通用图数据体检报告", html)
            self.assertIn("检查项", html)
            self.assertIn("关系表", md)
            self.assertIn("100.0", md)


class TestGraphCli(unittest.TestCase):
    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONIOENCODING"] = "utf-8"
        return subprocess.run(
            [sys.executable, "-m", "data_quality_copilot", *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def test_graph_cli_writes_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = _write_fixture(root, "1 2\n2 3\n")
            profile_path = root / "graph_profile_input.json"
            profile_path.write_text(json.dumps(profile, ensure_ascii=False), encoding="utf-8")
            outdir = root / "out"
            proc = self._run([
                "-i", str(root),
                "-o", str(outdir),
                "--mode", "network",
                "--network-profile", str(profile_path),
            ])
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertIn("layout=table-graph", proc.stdout)
            self.assertTrue((outdir / "graph_profile.json").exists())
            self.assertTrue((outdir / "report_zh.html").exists())
            payload = json.loads((outdir / "graph_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["meta"]["layout"], "table-graph")
            self.assertEqual(payload["summary"]["quality_score"], 100.0)

    def test_graph_cli_contract_failure_returns_3(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = _write_fixture(root, "1 2\n1 2\n")
            profile_path = root / "graph_profile_input.json"
            profile_path.write_text(json.dumps(profile, ensure_ascii=False), encoding="utf-8")
            outdir = root / "out"
            proc = self._run([
                "-i", str(root),
                "-o", str(outdir),
                "--mode", "network",
                "--network-profile", str(profile_path),
                "--contract", str(ROOT / "contracts" / "network_contract.json"),
            ])
            self.assertEqual(proc.returncode, 3, proc.stderr + proc.stdout)
            self.assertIn("验收契约未通过", proc.stderr)

    @unittest.skipUnless(
        (ROOT / "data/external/email_eu_core").exists(),
        "email-Eu-core demo data not present",
    )
    def test_email_eu_core_real_dataset_profile(self) -> None:
        profile = load_graph_profile(ROOT / "configs/email_eu_core_graph_profile.json")
        result = analyze_graph(ROOT / "data/external/email_eu_core", profile)
        summary = result["summary"]
        self.assertEqual(summary["nodes"], 1005)
        self.assertEqual(summary["edges"], 25571)
        self.assertEqual(summary["self_loops"], 642)
        self.assertEqual(summary["quality_score"], 100.0)
        self.assertEqual(summary["issue_counts"]["error"], 0)
        self.assertEqual(summary["issue_counts"]["warning"], 0)
        self.assertEqual(summary["checks"]["fail"], 0)


if __name__ == "__main__":
    unittest.main()
