"""Data contracts: acceptance gates and mode policy for a batch run.

The cleaning and scoring rules stay deterministic and versioned in code.  A
contract is the small, reviewable JSON file a business owner can edit to say
what "good enough to release" means for a given feed: quality floor, maximum
quarantine rate, minimum rows, and the default mode.  Keeping the schema in
code avoids letting a typo silently redefine the governed 18-column model.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

ALLOWED_MODES = ("auto", "shipment", "partial", "generic", "network")
DEFAULT_CONTRACT: Dict[str, Any] = {
    "name": "shipment-delivery-default",
    "version": "1.0",
    "description": "内置默认契约：不启用验收门，保持原有 CLI 行为。",
    "default_mode": "auto",
    "partial": {"min_fields": 5, "require_core_fields": True},
    "gates": {
        "min_clean_quality": None,
        "max_quarantine_rate": None,
        "min_clean_rows": None,
        "min_generic_hygiene": None,
        "min_network_score": None,
        "max_network_errors": None,
    },
}

_TOP_KEYS = {"name", "version", "description", "default_mode", "partial", "gates"}
_TOP_REQUIRED = {"name", "version", "description", "default_mode", "partial", "gates"}
_PARTIAL_KEYS = {"min_fields", "require_core_fields"}
_GATE_KEYS = set(DEFAULT_CONTRACT["gates"])


def default_contract() -> Dict[str, Any]:
    return copy.deepcopy(DEFAULT_CONTRACT)


def _merge(base: Dict[str, Any], override: Mapping[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(result.get(key), dict):
            nested = copy.deepcopy(result[key])
            nested.update({k: copy.deepcopy(v) for k, v in value.items()})
            result[key] = nested
        else:
            result[key] = copy.deepcopy(value)
    return result


def _require_number(value: Any, name: str, *, minimum: float | None = None, maximum: float | None = None) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"契约字段 {name} 必须是数字")
    if minimum is not None and value < minimum:
        raise ValueError(f"契约字段 {name} 不能小于 {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"契约字段 {name} 不能大于 {maximum}")


def validate_contract(contract: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate a merged contract and return a deep copy."""
    if not isinstance(contract, Mapping):
        raise ValueError("契约必须是 JSON 对象")
    unknown = set(contract) - _TOP_KEYS
    if unknown:
        raise ValueError("契约包含未知字段：" + ", ".join(sorted(unknown)))
    missing = _TOP_REQUIRED - set(contract)
    if missing:
        raise ValueError("契约缺少字段：" + ", ".join(sorted(missing)))
    for key in ("name", "version", "description"):
        if not isinstance(contract[key], str) or not contract[key].strip():
            raise ValueError(f"契约字段 {key} 必须是非空字符串")
    if contract["default_mode"] not in ALLOWED_MODES:
        raise ValueError(f"契约 default_mode 必须是 {ALLOWED_MODES} 之一")

    partial = contract.get("partial")
    if not isinstance(partial, Mapping):
        raise ValueError("契约 partial 必须是对象")
    extra = set(partial) - _PARTIAL_KEYS
    if extra:
        raise ValueError("契约 partial 包含未知字段：" + ", ".join(sorted(extra)))
    min_fields = partial.get("min_fields")
    if isinstance(min_fields, bool) or not isinstance(min_fields, int) or not 1 <= min_fields <= 18:
        raise ValueError("契约 partial.min_fields 必须是 1–18 的整数")
    if not isinstance(partial.get("require_core_fields"), bool):
        raise ValueError("契约 partial.require_core_fields 必须是 true/false")

    gates = contract.get("gates")
    if not isinstance(gates, Mapping):
        raise ValueError("契约 gates 必须是对象")
    extra = set(gates) - _GATE_KEYS
    if extra:
        raise ValueError("契约 gates 包含未知字段：" + ", ".join(sorted(extra)))
    for key, value in gates.items():
        if value is None:
            continue
        if key == "max_quarantine_rate":
            _require_number(value, key, minimum=0.0, maximum=1.0)
        elif key in ("min_clean_quality", "min_generic_hygiene", "min_network_score"):
            _require_number(value, key, minimum=0.0, maximum=100.0)
        elif key == "min_clean_rows":
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("契约字段 min_clean_rows 必须是非负整数")
        elif key == "max_network_errors":
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("契约字段 max_network_errors 必须是非负整数")
    return copy.deepcopy(dict(contract))


def load_contract(path: str | Path) -> Dict[str, Any]:
    raw_path = Path(path)
    if not raw_path.exists():
        raise FileNotFoundError(f"找不到契约文件：{raw_path}")
    try:
        payload = json.loads(raw_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"契约 JSON 无法解析：{exc}") from exc
    if not isinstance(payload, Mapping):
        raise ValueError("契约文件顶层必须是 JSON 对象")
    merged = _merge(DEFAULT_CONTRACT, payload)
    return validate_contract(merged)


def describe_contract(contract: Mapping[str, Any], source: str) -> Dict[str, Any]:
    return {
        "name": contract["name"],
        "version": contract["version"],
        "description": contract["description"],
        "default_mode": contract["default_mode"],
        "source": source,
    }


def evaluate_gates(
    contract: Mapping[str, Any],
    *,
    mode: str,
    quality_score: float | None = None,
    hygiene_score: float | None = None,
    rows_in: int | None = None,
    clean_rows: int | None = None,
    quarantined: int | None = None,
    network_score: float | None = None,
    network_errors: int | None = None,
) -> List[Dict[str, Any]]:
    """Evaluate the applicable contract gates, returning JSON-safe items."""
    gates = contract.get("gates", {})
    items: List[Dict[str, Any]] = []

    def add_text(
        gate_id: str,
        label: str,
        actual: Any,
        requirement: str,
        passed: bool,
        actual_text: str,
    ) -> None:
        items.append(
            {
                "id": gate_id,
                "label": label,
                "actual": actual,
                "actual_text": actual_text,
                "requirement": requirement,
                "passed": bool(passed),
            }
        )

    if mode in ("shipment", "partial"):
        min_quality = gates.get("min_clean_quality")
        if min_quality is not None:
            actual = None if quality_score is None else round(float(quality_score), 2)
            passed = actual is not None and actual >= float(min_quality)
            add_text(
                "min_clean_quality",
                "清洗后质量分",
                actual,
                f">= {float(min_quality):.2f}",
                passed,
                "无法取得" if actual is None else f"{actual:.2f}",
            )
        max_quarantine = gates.get("max_quarantine_rate")
        if max_quarantine is not None:
            rate = None
            if rows_in is not None and rows_in > 0 and quarantined is not None:
                rate = round(float(quarantined) / float(rows_in), 4)
            passed = rate is not None and rate <= float(max_quarantine)
            add_text(
                "max_quarantine_rate",
                "人工复核队列占比",
                rate,
                f"<= {float(max_quarantine) * 100:.1f}%",
                passed,
                "无法计算" if rate is None else f"{rate * 100:.1f}%",
            )
        min_rows = gates.get("min_clean_rows")
        if min_rows is not None:
            actual = clean_rows
            passed = actual is not None and actual >= int(min_rows)
            add_text(
                "min_clean_rows",
                "分析就绪行数",
                actual,
                f">= {int(min_rows):,}",
                passed,
                "无法取得" if actual is None else f"{int(actual):,}",
            )
    elif mode == "generic":
        min_hygiene = gates.get("min_generic_hygiene")
        if min_hygiene is not None:
            actual = None if hygiene_score is None else round(float(hygiene_score), 2)
            passed = actual is not None and actual >= float(min_hygiene)
            add_text(
                "min_generic_hygiene",
                "通用体检卫生分",
                actual,
                f">= {float(min_hygiene):.2f}",
                passed,
                "无法取得" if actual is None else f"{actual:.2f}",
            )
    elif mode == "network":
        min_network = gates.get("min_network_score")
        if min_network is not None:
            actual = None if network_score is None else round(float(network_score), 2)
            passed = actual is not None and actual >= float(min_network)
            add_text(
                "min_network_score",
                "网络质量分",
                actual,
                f">= {float(min_network):.2f}",
                passed,
                "无法取得" if actual is None else f"{actual:.2f}",
            )
        max_errors = gates.get("max_network_errors")
        if max_errors is not None:
            actual_errors = None if network_errors is None else int(network_errors)
            passed = actual_errors is not None and actual_errors <= int(max_errors)
            add_text(
                "max_network_errors",
                "结构/引用错误数",
                actual_errors,
                f"<= {int(max_errors)}",
                passed,
                "无法取得" if actual_errors is None else f"{actual_errors}",
            )
    return items


def add_cli_gate(items: Sequence[Mapping[str, Any]], threshold: float, score: float | None) -> List[Dict[str, Any]]:
    """Append the CLI's --fail-under threshold as one more gate item."""
    out = [dict(item) for item in items]
    actual = None if score is None else round(float(score), 2)
    passed = actual is not None and actual >= float(threshold)
    out.append(
        {
            "id": "cli_fail_under",
            "label": "质量分下限（--fail-under）",
            "actual": actual,
            "actual_text": "无法取得" if actual is None else f"{actual:.2f}",
            "requirement": f">= {float(threshold):.2f}",
            "passed": passed,
        }
    )
    return out


def gate_summary(items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    return {
        "passed": all(bool(item.get("passed")) for item in items),
        "items": [dict(item) for item in items],
    }
