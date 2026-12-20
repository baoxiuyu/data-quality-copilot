"""Column naming policy for partial shipments.

The cleaner works with the governed 18-column shipment schema.  Real exports
often rename fields (``Order Date``, ``Shipping Date``, ``Supplier``) or drop
some of them entirely.  This module keeps the alias table explicit and lets a
caller supply a JSON mapping file when the automatic naming guess is wrong.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

from .reference import RAW_COLUMNS

FIELD_LABELS: Dict[str, str] = {
    "shipment_id": "运单号",
    "booking_id": "订舱号",
    "order_date": "下单日期",
    "ship_date": "发运日期",
    "promised_date": "承诺日期",
    "delivery_date": "交付日期",
    "customer_id": "客户 ID",
    "vendor_id": "供应商 ID",
    "vendor_name": "供应商",
    "origin_country": "始发国家/地区",
    "destination_country": "目的国家/地区",
    "status": "状态",
    "quantity": "件数",
    "weight_kg": "重量 (kg)",
    "cost_usd": "成本 (USD)",
    "priority": "优先级",
    "delay_reason": "延迟原因",
    "on_time_flag": "准时标记",
}

# Fields whose presence makes it reasonable to offer partial shipment rules.
CORE_FIELDS = {
    "shipment_id",
    "booking_id",
    "order_date",
    "ship_date",
    "customer_id",
    "vendor_id",
    "vendor_name",
    "status",
}
PARTIAL_MIN_FIELDS = 5

# Keys are compared after normalising case, separators and whitespace, so the
# spellings below are intentionally human-friendly rather than identifier-safe.
FIELD_ALIASES: Dict[str, List[str]] = {
    "shipment_id": [
        "shipment id", "shipment no", "shipment number", "awb", "awb no",
        "waybill", "waybill no", "tracking number", "tracking no", "consignment id",
        "运单号", "运单编号", "货运单号", "快运单号", "快递单号", "物流单号",
    ],
    "booking_id": [
        "booking id", "booking no", "booking number", "booking reference",
        "订舱号", "订舱编号", "订舱单号",
    ],
    "order_date": [
        "order date", "po date", "purchase order date", "booking date", "order dt",
        "下单日期", "订单日期", "接单日期", "采购日期",
    ],
    "ship_date": [
        "ship date", "shipped date", "shipment date", "dispatch date", "departure date",
        "etd", "发运日期", "发货日期", "出运日期", "离港日期", "开船日期",
    ],
    "promised_date": [
        "promised date", "promise date", "scheduled date", "scheduled delivery",
        "promised delivery", "due date", "eta", "承诺日期", "预计到货日期",
        "预计送达日期", "计划到达日期",
    ],
    "delivery_date": [
        "delivery date", "delivered date", "actual delivery date", "actual delivery",
        "arrival date", "delivered on", "到达日期", "交付日期", "实际送达日期",
        "签收日期", "到货日期",
    ],
    "customer_id": [
        "customer id", "customer code", "customer no", "client id", "client code",
        "account id", "客户编号", "客户id", "客户号",
    ],
    "vendor_id": [
        "vendor id", "vendor code", "vendor no", "supplier id", "supplier code",
        "carrier id", "供应商编号", "供应商id", "供应商号", "承运商编号",
    ],
    "vendor_name": [
        "vendor name", "vendor", "supplier", "supplier name", "carrier",
        "forwarder", "forwarder name", "供应商", "供应商名称", "承运商", "货代",
        "货代公司",
    ],
    "origin_country": [
        "origin country", "origin", "origin nation", "country of origin",
        "shipper country", "departure country", "始发国", "始发国家", "起运国",
        "起运国家", "发货国", "发货国家",
    ],
    "destination_country": [
        "destination country", "destination", "destination nation",
        "country of destination", "consignee country", "arrival country", "目的国",
        "目的国家", "到达国", "到达国家", "收货国", "收货国家",
    ],
    "status": [
        "shipment status", "delivery status", "order status", "物流状态",
        "运单状态", "发货状态", "配送状态", "状态",
    ],
    "quantity": [
        "qty", "units", "units quantity", "piece count", "pieces", "数量", "件数",
        "箱数",
    ],
    "weight_kg": [
        "weight kg", "weight", "gross weight", "gross weight kg", "shipment weight",
        "weight (kg)", "重量", "重量kg", "毛重", "毛重kg", "重量(kg)",
    ],
    "cost_usd": [
        "cost usd", "cost", "amount", "amount usd", "total cost", "freight cost",
        "freight amount", "charge", "金额", "费用", "成本", "运费", "费用usd",
    ],
    "priority": [
        "urgency", "service level", "优先级", "紧急程度",
    ],
    "delay_reason": [
        "delay reason", "late reason", "exception reason", "reason", "延迟原因",
        "延误原因", "异常原因",
    ],
    "on_time_flag": [
        "on time flag", "ontime flag", "on time", "ontime", "ot flag", "是否准时",
        "准时标记",
    ],
}


def normalize_name(value: object) -> str:
    """Normalise a column label for alias comparison (CJK-safe)."""
    text = re.sub(r"\s+", " ", str(value).strip())
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", text.casefold())


_CANONICAL_BY_KEY: Dict[str, str] = {normalize_name(col): col for col in RAW_COLUMNS}
_ALIAS_BY_KEY: Dict[str, str] = {}
for _canonical, _aliases in FIELD_ALIASES.items():
    _ALIAS_BY_KEY[normalize_name(_canonical)] = _canonical
    for _alias in _aliases:
        _key = normalize_name(_alias)
        if _key in _ALIAS_BY_KEY and _ALIAS_BY_KEY[_key] != _canonical:
            # An explicit duplicate would be a data-governance defect; keep
            # the first owner instead of silently remapping a common word.
            continue
        _ALIAS_BY_KEY[_key] = _canonical


def infer_column_mapping(columns: Sequence[str]) -> Dict[str, str]:
    """Infer a source→canonical mapping from exact names first, then aliases."""
    mapping: Dict[str, str] = {}
    claimed: set[str] = set()

    for column in columns:
        target = _CANONICAL_BY_KEY.get(normalize_name(column))
        if target and target not in claimed:
            mapping[str(column)] = target
            claimed.add(target)

    for column in columns:
        if str(column) in mapping:
            continue
        target = _ALIAS_BY_KEY.get(normalize_name(column))
        if target and target not in claimed:
            mapping[str(column)] = target
            claimed.add(target)
    return mapping


def should_use_partial(
    present_fields: Sequence[str],
    *,
    min_fields: int = PARTIAL_MIN_FIELDS,
    require_core_fields: bool = True,
) -> bool:
    """Whether an auto-mode table has enough shipment structure to use rules."""
    present = set(present_fields)
    if len(present) < min_fields:
        return False
    return bool(present & CORE_FIELDS) if require_core_fields else True


def normalize_column_mapping(raw_mapping: Mapping[str, Any]) -> Dict[str, str]:
    """Validate a user-supplied mapping and return a clean string dict."""
    if not isinstance(raw_mapping, Mapping):
        raise ValueError("column map 必须是 JSON 对象，键=源列名，值=标准字段名")
    mapping: Dict[str, str] = {}
    targets: Dict[str, str] = {}
    for source, target in raw_mapping.items():
        source_text = str(source)
        target_text = str(target)
        if target_text not in RAW_COLUMNS:
            raise ValueError(
                f"column map 的目标字段不在运单 schema 中：{target_text!r}（源列 {source_text!r}）"
            )
        if target_text in targets:
            raise ValueError(
                f"column map 把两列映射到了同一个字段 {target_text!r}："
                f"{targets[target_text]!r} 与 {source_text!r}"
            )
        mapping[source_text] = target_text
        targets[target_text] = source_text
    return mapping


def load_column_mapping(path: str | Path) -> Dict[str, str]:
    """Read a flat JSON map or a wrapper with a ``mapping``/``columns`` key."""
    map_path = Path(path)
    if not map_path.exists():
        raise FileNotFoundError(f"找不到字段映射文件：{map_path}")
    try:
        payload = json.loads(map_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"字段映射 JSON 无法解析：{exc}") from exc
    if isinstance(payload, dict):
        for key in ("mapping", "columns", "column_map"):
            if isinstance(payload.get(key), dict):
                payload = payload[key]
                break
    return normalize_column_mapping(payload)


def apply_column_mapping(df: Any, mapping: Mapping[str, str]) -> Any:
    """Rename source columns to canonical names, refusing collisions."""
    if not mapping:
        return df.copy()
    missing = [source for source in mapping if source not in df.columns]
    if missing:
        raise ValueError("column map 中的源列不存在：" + ", ".join(map(str, missing)))
    renamed = df.rename(columns=dict(mapping))
    duplicated = [str(col) for col in renamed.columns[renamed.columns.duplicated()].tolist()]
    if duplicated:
        raise ValueError(
            "column map 产生重复列（目标列已存在或映射重复）：" + ", ".join(sorted(set(duplicated)))
        )
    return renamed
