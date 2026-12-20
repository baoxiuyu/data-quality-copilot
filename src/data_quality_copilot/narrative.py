"""Narrative generation: deterministic fallback + LLM prompt/validation."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List

ALLOWED_SEVERITIES = {"high", "medium", "low", "info"}
REQUIRED_KEYS = ["executive_summary", "analysis", "key_findings", "recommendations"]


def _pct(value: Any) -> str:
    if value is None:
        return "无法计算"
    return f"{float(value) * 100:.1f}%"


def _money(value: Any) -> str:
    if value is None:
        return "—"
    return f"${float(value):,.0f}"


def _top_missing(profile: Dict[str, Any]) -> List[tuple[str, int]]:
    missing = profile["quality"]["raw"].get("missing_by_column", {})
    return sorted(
        [(k, int(v)) for k, v in missing.items() if int(v) > 0],
        key=lambda kv: (-kv[1], kv[0]),
    )


def _top_rules(profile: Dict[str, Any]) -> List[tuple[str, int]]:
    rules = profile["quality"]["raw"].get("rule_failures", {})
    excluded = {"missing_required_rows", "duplicate_shipment_id_rows"}
    items = [(k, int(v)) for k, v in rules.items() if int(v) > 0 and k not in excluded]
    return sorted(items, key=lambda kv: (-kv[1], kv[0]))


def _worst_month(business: Dict[str, Any]) -> Dict[str, Any] | None:
    months = [m for m in business.get("monthly", []) if m.get("delivered", 0) >= 5]
    if not months:
        return None
    return min(months, key=lambda m: (m["on_time_rate"], m["month"]))


def _worst_vendor(business: Dict[str, Any]) -> Dict[str, Any] | None:
    vendors = [v for v in business.get("vendors", []) if v.get("delivered", 0) >= 5]
    if not vendors:
        return None
    return min(vendors, key=lambda v: (v["on_time_rate"], v["vendor"]))


def build_offline_narrative(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Build a fact-grounded narrative without calling an external LLM."""
    raw_q = profile["quality"]["raw"]
    clean_q = profile["quality"]["clean"]
    log = profile["cleaning"]
    biz = profile["business"]
    rows_raw = int(raw_q["rows"])
    rows_clean = int(clean_q["rows"])
    quarantined = int(log.get("quarantined", 0))
    dup_removed = int(log.get("exact_duplicates_removed", 0)) + int(
        log.get("conflicting_duplicate_rows_removed", 0)
    )

    missing = _top_missing(profile)
    rules = _top_rules(profile)
    raw_score = float(raw_q["overall"])
    clean_score = float(clean_q["overall"])
    missing_total = int(raw_q.get("missing_cells", 0))
    missing_rows = int(raw_q.get("rule_failures", {}).get("missing_required_rows", 0))

    on_time = biz.get("on_time_rate")
    delivered = int(biz.get("delivered_shipments", 0))
    total = int(biz.get("total_shipments", rows_clean))
    worst_month = _worst_month(biz)
    worst_vendor = _worst_vendor(biz)
    late = int(biz.get("late_shipments", 0))
    reasons = biz.get("delay_reasons", []) or []
    top_reason = reasons[0] if reasons else None

    exec_parts = [
        f"本批运单原始数据共 {rows_raw} 行。按 14 个必填业务字段计算，清洗前质量分 {raw_score:.1f}，"
        f"清洗后分析就绪集 {rows_clean} 行、质量分 {clean_score:.1f}。"
        f"流程规范化了日期、金额/数量和供应商/国家等口径，并隔离 {quarantined} 行需人工复核的记录"
        f"（去重移除 {dup_removed} 行）。"
    ]
    if delivered:
        exec_parts.append(
            f"业务侧，{delivered} 票已交付运单的平均准时率为 {_pct(on_time)}"
            + (f"，最弱月份为 {worst_month['month']}（{_pct(worst_month['on_time_rate'])}）。" if worst_month else "。")
        )
    if worst_vendor:
        exec_parts.append(
            f"供应商中 {worst_vendor['vendor']} 的准时率最低（{_pct(worst_vendor['on_time_rate'])}，"
            f"{worst_vendor['delivered']} 票已交付）。"
        )
    exec_summary = "".join(exec_parts)

    analysis: List[str] = []
    if missing:
        top_missing_text = "、".join(f"{k}（{v} 处）" for k, v in missing[:4])
        analysis.append(
            f"完整性方面，必填字段共有 {missing_total} 个空值，涉及 {missing_rows} 行；缺失最集中的字段为 "
            f"{top_missing_text}。这类问题会直接影响准时率、核心节点字段和供应商分组口径的可比性，"
            "因此本流程将含有关键字段缺失的记录单独隔离，而不是带着空值进入分析。"
        )
    else:
        analysis.append("完整性方面，必填字段没有发现空值；清洗器和质量规则仍会对后续批次持续做完整性检查。")

    if rules:
        rule_text = "、".join(f"{k}（{v} 行）" for k, v in rules[:4])
        analysis.append(
            f"在格式和规则层面，原始问题主要落在：{rule_text}。清洗器将可确定的格式差异映射为标准值"
            "（如国家、供应商别名、状态大小写和日期格式），无法可靠修复的记录进入隔离表并保留原因。"
        )
    else:
        analysis.append("在格式和规则层面，未发现日期、数值、状态或日期顺序类异常；清洗后分析就绪集通过全部确定性校验。")

    if delivered:
        month_text = ""
        if worst_month:
            month_text = f"最弱月份是 {worst_month['month']}（{_pct(worst_month['on_time_rate'])}，{worst_month['delivered']} 票已交付）。"
        delay_text = ""
        if late:
            delay_text = f"已交付运单中有 {late} 票延迟，平均延迟 {biz.get('late_avg_delay_days')} 天（仅对有实际延误的运单求平均）。"
        analysis.append(
            f"业务侧，{delivered} 票已交付运单的准时率为 {_pct(on_time)}，平均运输周期为 "
            f"{biz.get('avg_lead_time_days')} 天。{month_text}{delay_text}"
        )
        if worst_vendor:
            analysis.append(
                f"供应商维度，{worst_vendor['vendor']} 的准时率最低（{_pct(worst_vendor['on_time_rate'])}）；"
                "供应商之间的准时率差异应结合各家的票量和线路结构判断，不能只看一个百分比。"
                + (f" 延迟原因中，“{top_reason['reason']}”出现 {top_reason['count']} 次，优先用于复盘。" if top_reason else "")
            )
    else:
        analysis.append("分析就绪集中没有已交付运单，因此本期报告不计算准时率、延迟天数和供应商准时率排名。")

    key_findings = [
        {
            "severity": "high",
            "title": "清洗流程把不可直接分析的数据变成了可复核的数据集",
            "detail": (
                f"质量分由 {raw_score:.1f} 提高到 {clean_score:.1f}；去重移除 {dup_removed} 行，"
                f"{quarantined} 行被隔离并附带原因。"
            ),
        }
    ]
    if missing:
        top_col, top_count = missing[0]
        key_findings.append(
            {
                "severity": "medium",
                "title": f"缺失最集中于 {top_col}",
                "detail": f"该字段空值 {top_count} 处；原始表必填字段共 {missing_total} 个空值，涉及 {missing_rows} 行。",
            }
        )
    if rules:
        top_rule, top_rule_count = rules[0]
        key_findings.append(
            {
                "severity": "medium",
                "title": "规则命中以格式与一致性问题为主",
                "detail": f"最高频的非缺失类问题为 {top_rule}，共 {top_rule_count} 行；详细计数见质量规则表。",
            }
        )
    if delivered:
        key_findings.append(
            {
                "severity": "info",
                "title": "整体准时率与最弱月份",
                "detail": (
                    f"已交付运单准时率 {_pct(on_time)}"
                    + (f"，最低月份 {worst_month['month']} 为 {_pct(worst_month['on_time_rate'])}" if worst_month else "")
                    + "。"
                ),
            }
        )
    if worst_vendor:
        key_findings.append(
            {
                "severity": "info",
                "title": "供应商准时率存在差距",
                "detail": f"{worst_vendor['vendor']} 的准时率最低，为 {_pct(worst_vendor['on_time_rate'])}。",
            }
        )

    recommendations = [
        {
            "title": "在入口处约束关键字段",
            "detail": (
                "针对本批缺失最集中的字段，在订单/运单录入和接口层增加必填、日期格式与数值范围校验；"
                "不要让质量问题只在下游报表阶段暴露。"
            ),
        },
        {
            "title": "把别名映射做成受控参考表",
            "detail": (
                "供应商、国家、状态、优先级的口径统一应落到版本化参考表并指定负责人；"
                "清洗器只负责应用规则，规则变化需可审计。"
            ),
        },
        {
            "title": "隔离表进入人工复核闭环",
            "detail": (
                "隔离记录带有明确原因，应由业务/运营确认后补录或作废；"
                "把复核结论回流到规则和源系统，而不是直接删除。"
            ),
        },
        {
            "title": "建立周度运营视角",
            "detail": (
                "用同一套口径持续跟踪准时率、运输周期和供应商差异；"
                "先查票量足够且准时率偏低的月份和供应商，再回到线路和延迟原因调查。"
            ),
        },
        {
            "title": "继续保留质量分的透明度",
            "detail": (
                "质量分是四项透明指标的加权结果，只适合做同一流程内的前后对比；"
                "若用于跨业务对比，应先统一权重、阈值和数据范围。"
            ),
        },
    ]

    return {
        "executive_summary": exec_summary,
        "analysis": analysis,
        "key_findings": key_findings,
        "recommendations": recommendations,
    }


def build_prompt(profile: Dict[str, Any]) -> str:
    """Create a Chinese reporting prompt containing aggregates only (no row-level PII)."""
    safe_profile = {
        "dataset": profile.get("dataset", {}),
        "quality": profile.get("quality", {}),
        "cleaning": profile.get("cleaning", {}),
        "business": profile.get("business", {}),
    }
    return (
        "你是一名严谨的数据质量与运营分析报告编辑。请只根据下面的 JSON 指标撰写中文报告，"
        "不要编造数据，也不要提及任何单条运单的明细。用业务人员能理解的语言解释：\n"
        "1) 质量分变化与主要质量问题；2) 清洗与隔离做了什么；3) 准时率、月份和供应商差异；"
        "4) 下一步建议。\n\n"
        "请只输出一个 JSON 对象（不要 markdown 代码块），结构必须为：\n"
        '{"executive_summary":"一段话", "analysis":["分析段落", "..."], '
        '"key_findings":[{"title":"...","detail":"...","severity":"high|medium|low|info"}], '
        '"recommendations":[{"title":"...","detail":"..."}]}\n'
        "要求：executive_summary 1 段；analysis 3-5 段；key_findings 3-5 条；recommendations 3-5 条。"
        "只使用给定指标中的数字；若某指标为 null，不要自行补数。\n\n"
        "指标 JSON：\n" + json.dumps(safe_profile, ensure_ascii=False, indent=2)
    )


def extract_json(text: str) -> Dict[str, Any]:
    """Extract the first JSON object from a model reply (fences or prose allowed)."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Empty LLM response")
    stripped = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", stripped, flags=re.IGNORECASE)
    if fence:
        stripped = fence.group(1).strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No JSON object found in LLM response")
    payload = json.loads(stripped[start:end + 1])
    if not isinstance(payload, dict):
        raise ValueError("LLM response JSON must be an object")
    return payload


def validate_narrative(payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Narrative must be a JSON object")
    for key in REQUIRED_KEYS:
        if key not in payload:
            raise ValueError(f"Narrative missing key: {key}")
    if not isinstance(payload["executive_summary"], str) or not payload["executive_summary"].strip():
        raise ValueError("executive_summary must be a non-empty string")
    if not isinstance(payload["analysis"], list) or not all(isinstance(x, str) for x in payload["analysis"]):
        raise ValueError("analysis must be a list of strings")
    for field in ("key_findings", "recommendations"):
        items = payload[field]
        if not isinstance(items, list):
            raise ValueError(f"{field} must be a list")
        for item in items:
            if not isinstance(item, dict) or not item.get("title") or not item.get("detail"):
                raise ValueError(f"{field} items need title and detail")
            if field == "key_findings":
                severity = item.get("severity", "info")
                if severity not in ALLOWED_SEVERITIES:
                    raise ValueError(f"invalid severity: {severity}")
                item["severity"] = severity
    # Keep a tight but valid object; extra keys from a model are harmless.
    return {
        "executive_summary": payload["executive_summary"].strip(),
        "analysis": [x.strip() for x in payload["analysis"]],
        "key_findings": payload["key_findings"],
        "recommendations": payload["recommendations"],
    }
