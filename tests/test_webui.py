"""End-to-end checks for the local data-quality workbench (stdlib only).

Run with:
    PYTHONPATH=src python -m unittest tests.test_webui -v
"""
from __future__ import annotations

import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from data_quality_copilot.webui import WebError, make_server, process_request  # noqa: E402


class WebUIApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_server(port=0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _post(self, payload: dict) -> tuple[int, dict]:
        req = urllib.request.Request(
            self.base + "/api/run",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return res.status, json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_page_has_no_inline_error_box_on_load(self):
        with urllib.request.urlopen(self.base + "/", timeout=5) as res:
            page = res.read().decode("utf-8")
        self.assertEqual(res.status, 200)
        # Before any request, the alert must be hidden by CSS (class msg only).
        self.assertIn('class="msg" id="msg"', page)
        # No external resources: the only URL-ish strings are an inline SVG
        # namespace (data URI) and text; there are no linked scripts/styles/images.
        self.assertNotIn("<script src=", page)
        self.assertNotIn('href="http', page)
        self.assertNotIn('src="http', page)

    def test_demo_returns_shipment_result_and_downloadable_files(self):
        status, summary = self._post({"kind": "demo", "mode": "auto"})
        self.assertEqual(status, 200)
        self.assertEqual(summary["mode"], "shipment")
        names = {f["name"] for f in summary["files"]}
        self.assertIn("report_zh.html", names)
        self.assertIn("cleaned_shipments.csv", names)
        self.assertIn("quarantine_shipments.csv", names)
        job = summary["job_id"]
        with urllib.request.urlopen(self.base + f"/api/file/{job}/report_zh.html", timeout=5) as res:
            html = res.read().decode("utf-8")
        self.assertIn("运单", html)
        self.assertNotIn("https://", html)
        with urllib.request.urlopen(self.base + f"/api/file/{job}/cleaned_shipments.csv", timeout=5) as res:
            disposition = res.headers.get("Content-Disposition", "")
            body = res.read().decode("utf-8-sig")
        self.assertIn("attachment", disposition)
        self.assertGreater(len(body.splitlines()), 600)

    def test_paste_generic_table_and_bad_inputs(self):
        text = (
            "order_id\tdate\tamount\tcity\n"
            "A001\t2025-01-03\t128.50\tShenzhen\n"
            "A002\t\t20\tGuangzhou\n"
            "A001\t2025-01-03\t128.50\tShenzhen\n"
        )
        status, summary = self._post({"kind": "paste", "text": text, "mode": "auto"})
        self.assertEqual(status, 200)
        self.assertEqual(summary["mode"], "generic")
        self.assertEqual(summary["dataset"], "pasted_table.csv")
        status, err = self._post({"kind": "paste", "text": "  ", "mode": "auto"})
        self.assertEqual(status, 400)
        self.assertTrue(err.get("error"))
        status, err = self._post({"kind": "file", "filename": "old.xls", "data_b64": "QQ==", "mode": "auto"})
        self.assertEqual(status, 400)
        self.assertIn(".xls", err.get("error", ""))

    def test_missing_job_file_is_404(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(self.base + "/api/file/nope/report_zh.html", timeout=5)
        self.assertEqual(ctx.exception.code, 404)

    def test_invalid_mode_is_rejected_without_crashing(self):
        with self.assertRaises(WebError):
            process_request({"kind": "paste", "text": "a,b\n1,2\n", "mode": "network"})


if __name__ == "__main__":
    unittest.main()
