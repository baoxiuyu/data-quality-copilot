#!/usr/bin/env python
"""Run one repeatable data-quality check for a scheduler / cron / CI job.

Examples
--------
    python scripts/scheduled_check.py \\
        --input data/shipments_raw.csv \\
        --contract contracts/shipment_contract.json

    python scripts/scheduled_check.py \\
        --input data/shipments_partial_demo.csv \\
        --contract contracts/shipment_contract.json \\
        --label "partial-feed" --always-notify \\
        -- --mode partial --column-map mapping.json

Each run gets its own timestamped directory under ``runs/``.  The run result is
appended to ``runs/scheduled_runs.jsonl``; when an alert is needed, a concise
JSON payload is POSTed to ``--webhook-url`` (or ``DQC_ALERT_WEBHOOK``).
Exit codes: CLI exit code (0 pass, 2 error, 3 gate failed), 4 if the run passed
but the requested notification failed to send, 124 on timeout.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from data_quality_copilot.monitor import (  # noqa: E402
    append_jsonl,
    build_alert_payload,
    build_run_summary,
    find_profile,
    post_json,
)


def _parse_args(argv: list[str] | None = None) -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(
        description="Run data-quality-copilot and record a scheduler-friendly result.",
        epilog="Unknown options are forwarded to data_quality_copilot (use -- to separate).",
    )
    parser.add_argument("-i", "--input", required=True, help="CSV/TSV/whitespace/XLSX input")
    parser.add_argument("--contract", default=None, help="contract JSON with acceptance gates")
    parser.add_argument("--runs-dir", default=str(ROOT / "runs"), help="where timestamped run folders live")
    parser.add_argument("--log-file", default=None, help="JSONL log path (default: <runs-dir>/scheduled_runs.jsonl)")
    parser.add_argument("--webhook-url", default=os.environ.get("DQC_ALERT_WEBHOOK", ""),
                        help="HTTP(S) endpoint for failure alerts (or env DQC_ALERT_WEBHOOK)")
    parser.add_argument("--always-notify", action="store_true", help="also send webhook for passing runs")
    parser.add_argument("--label", default="", help="human-friendly feed or job label")
    parser.add_argument("--timeout", type=float, default=600.0, help="CLI timeout in seconds (default 600)")
    parser.add_argument("--verbose", action="store_true", help="echo captured CLI output")
    args, extra = parser.parse_known_args(argv)
    if extra and extra[0] == "--":
        extra = extra[1:]
    return args, extra


def _run_dir(runs_dir: Path, input_name: str) -> Path:
    stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in Path(input_name).stem)[:40] or "run"
    candidate = runs_dir / f"{stamp}_{stem}"
    counter = 2
    while candidate.exists():
        candidate = runs_dir / f"{stamp}_{stem}_{counter}"
        counter += 1
    return candidate


def main(argv: list[str] | None = None) -> int:
    args, extra = _parse_args(argv)
    started = time.monotonic()
    run_at = datetime.now().astimezone().isoformat(timespec="seconds")
    input_path = Path(args.input).expanduser().resolve()
    contract_path = Path(args.contract).expanduser().resolve() if args.contract else None
    runs_dir = Path(args.runs_dir).expanduser().resolve()
    runs_dir.mkdir(parents=True, exist_ok=True)
    log_path = Path(args.log_file).expanduser().resolve() if args.log_file else runs_dir / "scheduled_runs.jsonl"
    run_dir = _run_dir(runs_dir, input_path.name)

    command = [
        sys.executable,
        "-m",
        "data_quality_copilot",
        "-i",
        str(input_path),
        "-o",
        str(run_dir),
    ]
    if contract_path:
        command += ["--contract", str(contract_path)]
    command += extra

    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    stdout = stderr = ""
    try:
        completed = subprocess.run(
            command,
            cwd=Path.cwd(),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=args.timeout,
        )
        exit_code = completed.returncode
        stdout, stderr = completed.stdout or "", completed.stderr or ""
    except subprocess.TimeoutExpired as exc:
        exit_code = 124
        stdout = exc.stdout if isinstance(exc.stdout, str) else (exc.stdout or b"").decode("utf-8", "replace")
        stderr = (
            exc.stderr if isinstance(exc.stderr, str) else (exc.stderr or b"").decode("utf-8", "replace")
        ) + f"\nTIMEOUT after {args.timeout:g}s"

    if args.verbose:
        sys.stdout.write(stdout)
        sys.stderr.write(stderr)

    profile = find_profile(run_dir)
    mode = (profile or {}).get("meta", {}).get("mode") if profile else None
    if not mode:
        for name, candidate_mode in (
            ("quality_report.json", "shipment"),
            ("partial_quality_report.json", "partial"),
            ("generic_profile.json", "generic"),
        ):
            if (run_dir / name).exists():
                mode = candidate_mode
                break
    duration_ms = int((time.monotonic() - started) * 1000)
    record: Dict[str, Any] = build_run_summary(
        run_at=run_at,
        label=args.label,
        input_path=str(input_path),
        outdir=str(run_dir),
        command=command,
        exit_code=exit_code,
        mode=mode,
        profile=profile,
        stdout=stdout,
        stderr=stderr,
        duration_ms=duration_ms,
    )

    should_notify = bool(args.always_notify or exit_code != 0)
    webhook: Dict[str, Any] = {"attempted": False, "reason": "no alert needed" if not should_notify else "no webhook configured"}
    if should_notify and args.webhook_url:
        payload = build_alert_payload(
            run_at=run_at,
            label=args.label,
            input_path=str(input_path),
            outdir=str(run_dir),
            exit_code=exit_code,
            mode=mode,
            contract=(profile or {}).get("contract"),
            gates=(profile or {}).get("gates"),
        )
        ok, message = post_json(args.webhook_url, payload)
        webhook = {"attempted": True, "ok": ok, "message": message}
    record["webhook"] = webhook

    (run_dir / "run_summary.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    append_jsonl(log_path, record)

    print(f"RUN {run_at} status={record['status']} mode={mode or 'unknown'} exit={exit_code}")
    print(f"input={input_path}")
    print(f"outdir={run_dir}")
    gates = record.get("gates") or {}
    for item in gates.get("items", []):
        mark = "PASS" if item.get("passed") else "FAIL"
        print(
            f"  [{mark}] {item.get('label')}: {item.get('actual_text')} (要求 {item.get('requirement')})"
        )
    if webhook.get("attempted"):
        print(f"webhook: {'ok' if webhook.get('ok') else 'failed'} ({webhook.get('message')})")
    else:
        print(f"webhook: skipped ({webhook.get('reason')})")
    print(f"log: {log_path}")

    if exit_code != 0:
        return exit_code
    if webhook.get("attempted") and not webhook.get("ok"):
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
