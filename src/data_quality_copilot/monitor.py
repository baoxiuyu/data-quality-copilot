"""Helpers for repeatable scheduled runs and alert payloads."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

PROFILE_FILES = (
    "quality_report.json",
    "partial_quality_report.json",
    "generic_profile.json",
)


def find_profile(outdir: str | Path) -> Dict[str, Any] | None:
    """Return the report JSON produced by a run, if it exists."""
    root = Path(outdir)
    for name in PROFILE_FILES:
        path = root / name
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return None
    return None


def append_jsonl(path: str | Path, record: Mapping[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(dict(record), ensure_ascii=False, sort_keys=False)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def build_alert_payload(
    *,
    run_at: str,
    label: str | None,
    input_path: str,
    outdir: str,
    exit_code: int,
    mode: str | None,
    contract: Mapping[str, Any] | None,
    gates: Mapping[str, Any] | None,
) -> Dict[str, Any]:
    items = list((gates or {}).get("items") or [])
    passed = bool(exit_code == 0)
    failed = [
        {
            "label": item.get("label"),
            "actual": item.get("actual_text"),
            "requirement": item.get("requirement"),
        }
        for item in items
        if not item.get("passed")
    ]
    return {
        "event": "data_quality_gate",
        "status": "PASS" if passed else "FAIL",
        "label": label or "",
        "run_at": run_at,
        "input": Path(input_path).name,
        "outdir": outdir,
        "exit_code": exit_code,
        "mode": mode,
        "contract": contract or None,
        "gates_passed": None if not items else bool((gates or {}).get("passed")),
        "failed_gates": failed,
    }


def post_json(url: str, payload: Mapping[str, Any], timeout: float = 10.0) -> Tuple[bool, str]:
    """POST a JSON payload; return (ok, small diagnostic text)."""
    body = json.dumps(dict(payload), ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "data-quality-copilot/0.3",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read(2048)
            status = int(getattr(response, "status", 200))
            return 200 <= status < 300, f"HTTP {status}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}: {exc.reason}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _safe_tail(text: str, limit: int = 2000) -> str:
    return text[-limit:]


def build_run_summary(
    *,
    run_at: str,
    label: str | None,
    input_path: str,
    outdir: str,
    command: List[str],
    exit_code: int,
    mode: str | None,
    profile: Mapping[str, Any] | None,
    stdout: str,
    stderr: str,
    duration_ms: int,
) -> Dict[str, Any]:
    profile = profile or {}
    contract = profile.get("contract")
    gates = profile.get("gates")
    return {
        "run_at": run_at,
        "label": label or "",
        "input": input_path,
        "outdir": outdir,
        "command": command,
        "exit_code": exit_code,
        "status": "pass" if exit_code == 0 else ("gate_failed" if exit_code == 3 else "error"),
        "mode": mode,
        "contract": contract,
        "gates": gates,
        "duration_ms": duration_ms,
        "stdout_tail": _safe_tail(stdout),
        "stderr_tail": _safe_tail(stderr),
    }
