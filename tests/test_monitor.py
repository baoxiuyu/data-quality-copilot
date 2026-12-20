"""Tests for monitor helpers and the scheduled runner."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from data_quality_copilot.monitor import (  # noqa: E402
    append_jsonl,
    build_alert_payload,
    find_profile,
    post_json,
)


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        self.server.received = self.rfile.read(length)  # type: ignore[attr-defined]
        self.server.content_type = self.headers.get("Content-Type")  # type: ignore[attr-defined]
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args: object) -> None:
        return


class TestMonitorHelpers(unittest.TestCase):
    def test_find_profile_and_append_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outdir = Path(tmp) / "out"
            outdir.mkdir()
            self.assertIsNone(find_profile(outdir))
            (outdir / "generic_profile.json").write_text('{"meta": {"mode": "generic"}}', encoding="utf-8")
            self.assertEqual(find_profile(outdir)["meta"]["mode"], "generic")
            log = Path(tmp) / "nested" / "runs.jsonl"
            append_jsonl(log, {"status": "pass"})
            append_jsonl(log, {"status": "fail"})
            lines = log.read_text(encoding="utf-8").splitlines()
            self.assertEqual([json.loads(line)["status"] for line in lines], ["pass", "fail"])

    def test_build_alert_payload_lists_failed_gates(self) -> None:
        payload = build_alert_payload(
            run_at="2026-01-01T00:00:00+08:00",
            label="daily-feed",
            input_path="/tmp/x.csv",
            outdir="/tmp/out",
            exit_code=3,
            mode="partial",
            contract={"name": "c", "version": "1.0"},
            gates={
                "passed": False,
                "items": [
                    {"label": "quality", "actual_text": "90.0", "requirement": ">= 95.0", "passed": False},
                    {"label": "rows", "actual_text": "10", "requirement": ">= 1", "passed": True},
                ],
            },
        )
        self.assertEqual(payload["status"], "FAIL")
        self.assertEqual(payload["input"], "x.csv")
        self.assertEqual(payload["failed_gates"], [{"label": "quality", "actual": "90.0", "requirement": ">= 95.0"}])

    def test_post_json_to_local_server(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.handle_request, daemon=True)
        thread.start()
        try:
            ok, message = post_json(
                f"http://127.0.0.1:{server.server_port}/hook",
                {"event": "data_quality_gate", "status": "FAIL", "label": "测试"},
                timeout=5,
            )
        finally:
            thread.join(timeout=5)
            server.server_close()
        self.assertTrue(ok, message)
        self.assertEqual(message, "HTTP 204")
        self.assertIn("application/json", server.content_type)  # type: ignore[attr-defined]
        received = json.loads(server.received.decode("utf-8"))  # type: ignore[attr-defined]
        self.assertEqual(received["label"], "测试")


class TestScheduledRunner(unittest.TestCase):
    def test_runner_records_gate_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = Path(tmp) / "runs"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(SRC)
            env["PYTHONIOENCODING"] = "utf-8"
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "scheduled_check.py"),
                    "--input",
                    str(ROOT / "data" / "shipments_partial_demo.csv"),
                    "--contract",
                    str(ROOT / "contracts" / "shipment_contract.json"),
                    "--runs-dir",
                    str(runs_dir),
                    "--label",
                    "demo",
                    "--",
                    "--mode",
                    "partial",
                    "--fail-under",
                    "100",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=180,
            )
            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertIn("status=gate_failed", result.stdout)
            records = [
                json.loads(line)
                for line in (runs_dir / "scheduled_runs.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(len(records), 1)
            record = records[0]
            self.assertEqual(record["exit_code"], 3)
            self.assertEqual(record["status"], "gate_failed")
            self.assertEqual(record["mode"], "partial")
            self.assertFalse(record["gates"]["passed"])
            run_dirs = [p for p in runs_dir.iterdir() if p.is_dir()]
            self.assertEqual(len(run_dirs), 1)
            self.assertTrue((run_dirs[0] / "run_summary.json").exists())
            summary = json.loads((run_dirs[0] / "run_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["label"], "demo")


if __name__ == "__main__":
    unittest.main()
