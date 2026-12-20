"""Report rendering for the partial-schema shipment mode."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Sequence

from .contract_report import gate_banner_html, gate_markdown_lines
from .mapping import FIELD_LABELS
from .reporting import CSS as BASE_CSS
from .reporting import _local_time, esc, fnum, pct, svg_quality_ring

SEVERITY_LABELS = {"high": "重要", "medium": "关注", "low": "提示", "info": "观察"}
INDICATOR_LABELS = {
    "total_shipments": "运单总数",
    "delivered_shipments": "已交付运单",
    "on_time_shipments": "准时交付运单",
    "on_time_rate": "准时率",
    "late_shipments": "延误运单",
    "late_avg_delay_days": "平均延误天数",
    "avg_lead_time_days": "平均运输周期（天）",
    "total_cost_usd": "总成本（USD）",
    "total_weight_kg": "总重量（kg）",
    "total_quantity": "总件数",
    "status_counts": "状态分布",
    "monthly": "月度表现",
    "vendors": "供应商准时率",
    "delay_reasons": "延误原因",
}
COMPONENT_LABELS = {
    "completeness": "完整性",
    "validity": "有效性",
    "uniqueness": "唯一性",
    "consistency": "一致性",
}

EXTRA_CSS = r"""
.hero-partial { grid-template-columns: 1.45fr .7fr; }
.hero-partial .hero-score { justify-content: flex-end; }
.hero-partial .ring { width: min(236px, 100%); }
.hero-partial .hero-note { max-width: 330px; }
.field-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.field-card { background: #F4EEE2; border-radius: 14px; padding: 16px 18px; }
.field-card h3 { margin: 0 0 8px; font-size: 13px; }
.field-card p { margin: 0; color: var(--muted); font-size: 12px; line-height: 1.7; }
.chips { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 8px; }
.chip { display: inline-block; border-radius: 999px; padding: 4px 10px; font-size: 11px; line-height: 1.5; background: var(--teal-soft); color: #194A42; }
.chip.missing { background: #F1C3B5; color: #7A2B1E; }
.chip.soft { background: #E4E8E2; color: #4B5A55; }
.q-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 14px; }
.q-card { background: #F4EEE2; border-radius: 14px; padding: 14px 16px; }
.q-card span { display: block; color: var(--muted); font-size: 11px; }
.q-card b { display: block; margin-top: 5px; font-family: Georgia, "Times New Roman", serif; font-size: 28px; }
.q-card small { display: block; margin-top: 4px; color: var(--muted); font-size: 10px; line-height: 1.6; }
.q-card.off b { color: #9A7A62; }
.indicator-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 14px; }
.indicator { background: #F4EEE2; border-radius: 14px; padding: 14px 16px; }
.indicator span { display: block; color: var(--muted); font-size: 11px; }
.indicator b { display: block; margin-top: 5px; font-family: Georgia, "Times New Roman", serif; font-size: 25px; }
.indicator small { display: block; margin-top: 4px; color: var(--muted); font-size: 10px; }
.indicator.off b { color: #9A7A62; font-size: 17px; }
.missing-box { background: #F8E9E2; border-radius: 14px; padding: 16px 18px; margin-bottom: 14px; }
.missing-box h3 { margin: 0 0 8px; font-size: 14px; color: #7A2B1E; }
.missing-box p, .missing-box li { margin: 4px 0; color: #6F4A3E; font-size: 12px; line-height: 1.7; }
.missing-box ul { margin: 6px 0 0; padding-left: 18px; }
.mapping-note { font-size: 11px; color: var(--muted); line-height: 1.7; }
@media (max-width: 900px) {
  .hero-partial { grid-template-columns: 1fr; }
  .hero-partial .hero-score { justify-content: flex-start; }
  .field-grid { grid-template-columns: 1fr; }
  .q-grid, .indicator-grid { grid-template-columns: 1fr 1fr; }
}
@media (max-width: 560px) {
  .q-grid, .indicator-grid { grid-template-columns: 1fr 1fr; }
}
@media print {
  .hero-partial { background: #10201D !important; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .panel, .field-card, .q-card, .indicator { break-inside: avoid; box-shadow: none; }
}
"""


def _fields_html(fields: Sequence[str], css: str = "") -> str:
    if not fields:
        return "<span class='small-muted'>无</span>"
    return " ".join(
        f"<span class='chip {css}'>{esc(FIELD_LABELS.get(field, field))}</span>" for field in fields
    )


def _component_value(quality: Dict[str, Any], key: str) -> str:
    if quality.get(key) is None:
        return "—"
    return pct(quality[key], 1)


def _component_card(quality: Dict[str, Any], key: str) -> str:
    value = _component_value(quality, key)
    basis = (quality.get("basis") or {}).get(key, "")
    off = " off" if quality.get(key) is None else ""
    return (
        f"<div class='q-card{off}'><span>{esc(COMPONENT_LABELS.get(key, key))}</span>"
        f"<b>{esc(value)}</b><small>{esc(basis)}</small></div>"
    )


def _indicator_text(business: Dict[str, Any], key: str) -> str:
    value = business.get(key)
    if value is None:
        return "—"
    if key.endswith("_rate") or key in {"on_time_rate"}:
        return pct(value, 1)
    if key.endswith("_days"):
        return fnum(value, 2)
    if key == "total_quantity":
        return fnum(value, 1)
    if key == "total_cost_usd":
        return fnum(value, 2)
    return fnum(value, 0)


def _indicator_card(business: Dict[str, Any], key: str, missing: Dict[str, List[str]]) -> str:
    label = INDICATOR_LABELS.get(key, key)
    if key in missing:
        missing_txt = "、".join(FIELD_LABELS.get(field, field) for field in missing[key])
        return (
            f"<div class='indicator off'><span>{esc(label)}</span><b>不可评估</b>"
            f"<small>缺少：{esc(missing_txt)}</small></div>"
        )
    return f"<div class='indicator'><span>{esc(label)}</span><b>{esc(_indicator_text(business, key))}</b><small>基于可用字段</small></div>"


def _status_counts_text(business: Dict[str, Any]) -> str:
    counts = business.get("status_counts") or {}
    if not counts:
        return "—"
    return " · ".join(f"{esc(k)}: {int(v):,}" for k, v in counts.items())


def _monthly_table(business: Dict[str, Any]) -> str:
    rows = business.get("monthly")
    if not rows:
        return "<p class='small-muted'>当前字段无法生成月度表（需要 status 与 order_date）。</p>"
    body = []
    for row in rows:
        body.append(
            "<tr>"
            f"<td>{esc(row.get('month', '—'))}</td>"
            f"<td class='num'>{int(row.get('delivered', 0)):,}</td>"
            f"<td class='num'>{esc('—' if row.get('on_time_rate') is None else pct(row['on_time_rate'], 1))}</td>"
            f"<td class='num'>{esc('—' if row.get('avg_lead_time_days') is None else fnum(row['avg_lead_time_days'], 2))}</td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap'><table><thead><tr><th>月份</th><th class='num'>已交付</th>"
        "<th class='num'>准时率</th><th class='num'>平均周期（天）</th></tr></thead><tbody>"
        + "".join(body) + "</tbody></table></div>"
    )


def _vendors_table(business: Dict[str, Any]) -> str:
    rows = business.get("vendors")
    if not rows:
        return "<p class='small-muted'>当前字段无法生成供应商表（需要 vendor_name 与 status）。</p>"
    body = []
    for row in rows:
        rate = row.get("on_time_rate")
        on_time = row.get("on_time")
        body.append(
            "<tr>"
            f"<td>{esc(row.get('vendor', '—'))}</td>"
            f"<td class='num'>{int(row.get('delivered', 0)):,}</td>"
            f"<td class='num'>{'—' if on_time is None else f'{int(on_time):,}'}</td>"
            f"<td class='num'>{'—' if rate is None else pct(rate, 1)}</td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap'><table><thead><tr><th>供应商</th><th class='num'>已交付</th>"
        "<th class='num'>准时</th><th class='num'>准时率</th></tr></thead><tbody>"
        + "".join(body) + "</tbody></table></div>"
    )


def _delay_reasons_html(business: Dict[str, Any]) -> str:
    items = business.get("delay_reasons")
    if items is None:
        return "<p class='small-muted'>当前字段无法判断延误原因（需要 delay_reason、status、delivery_date、promised_date）。</p>"
    if not items:
        return "<p class='small-muted'>已交付运单里没有可用的延误原因记录。</p>"
    rows = "".join(
        f"<tr><td>{esc(item.get('reason', ''))}</td><td class='num'>{int(item.get('count', 0)):,}</td></tr>"
        for item in items
    )
    return (
        "<div class='table-wrap'><table><thead><tr><th>延误原因</th><th class='num'>运单数</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>"
    )


def _rule_table(quality: Dict[str, Any]) -> str:
    failures = quality.get("rule_failures") or {}
    labels = {
        "missing_present_fields_rows": "可用字段有缺失",
        "invalid_date_rows": "无效日期",
        "invalid_numeric_rows": "无效数值/格式",
        "domain_violation_rows": "取值超出业务范围",
        "unknown_status_rows": "未知状态",
        "unknown_country_rows": "未知国家/地区",
        "unknown_vendor_rows": "未知供应商",
        "date_order_violation_rows": "日期顺序矛盾",
        "status_date_violation_rows": "状态与交付日期矛盾",
        "on_time_flag_mismatch_rows": "准时标记与日期不符",
        "duplicate_shipment_id_rows": "重复运单 ID",
    }
    rows = [
        f"<tr><td>{esc(labels.get(key, key))}</td><td class='num'>{int(value):,}</td></tr>"
        for key, value in failures.items()
        if int(value) > 0
    ]
    if not rows:
        return "<p class='small-muted'>当前可用字段没有触发规则，或规则不适用于当前字段组合。</p>"
    return (
        "<div class='table-wrap'><table><thead><tr><th>规则（原始表）</th><th class='num'>命中行数</th></tr></thead>"
        "<tbody>" + "".join(rows) + "</tbody></table></div>"
    )


def _dataset_note(profile: Dict[str, Any]) -> str:
    return (
        profile.get("dataset", {}).get("note")
        or "部分字段运单分析：只评估当前可用字段；缺失输入的业务指标明确标记，不推填补缺。"
    )


def _quality_summary(profile: Dict[str, Any]) -> str:
    raw, clean = profile["quality"]["raw"], profile["quality"]["clean"]
    return (
        f"当前表包含 {len(profile['available_fields'])} 个可识别运单字段；"
        f"清洗前质量 {raw['overall']:.1f}，清洗后分析就绪 {clean['rows']:,} 行、"
        f"质量 {clean['overall']:.1f}。"
        f"隔离 {profile['cleaning'].get('quarantined', 0):,} 行；"
        "被隔离的只是当前可用规则能判定的记录，不把缺列等同于缺数据。"
    )


def render_partial_html(profile: Dict[str, Any]) -> str:
    meta = profile["meta"]
    dataset = profile["dataset"]
    clean_q = profile["quality"]["clean"]
    raw_q = profile["quality"]["raw"]
    business = profile["business"]
    cleaning = profile["cleaning"]
    available = profile["available_fields"]
    missing = profile["missing_fields"]
    missing_inputs = business.get("missing_inputs", {})
    score = float(clean_q.get("overall") or 0)
    source_name = dataset.get("name", "unnamed.csv")
    generated = _local_time(meta.get("generated_at", ""))
    note = _dataset_note(profile)
    mapping = profile.get("mapping") or {}

    mapping_html = ""
    if mapping:
        mode = mapping.get("mode", "auto")
        if mode == "file":
            text = f"字段映射：手动文件（{mapping.get('path', '')}）；共 {len(mapping.get('applied', {}))} 条。"
        else:
            text = f"字段映射：自动别名匹配 {len(mapping.get('applied', {}))} 列。"
        unmapped = mapping.get("unmapped") or []
        if unmapped:
            text += " 未识别的源列：" + "、".join(str(col) for col in unmapped[:12])
            if len(unmapped) > 12:
                text += f" 等 {len(unmapped)} 列"
        mapping_html = f"<p class='mapping-note'>{esc(text)}</p>"

    top_indicators = ["total_shipments", "delivered_shipments", "on_time_rate", "avg_lead_time_days"]
    indicator_cards = "".join(_indicator_card(business, key, missing_inputs) for key in top_indicators)

    unavailable_rows = []
    for key in business.get("unavailable_indicators", []):
        if key in {"monthly", "vendors", "delay_reasons", "status_counts"}:
            continue
        missing_txt = "、".join(FIELD_LABELS.get(field, field) for field in missing_inputs.get(key, []))
        unavailable_rows.append(
            f"<li><b>{esc(INDICATOR_LABELS.get(key, key))}</b> — 缺少：{esc(missing_txt)}</li>"
        )
    unavailable_html = (
        "<div class='missing-box'><h3>不可评估指标</h3>"
        + ("<ul>" + "".join(unavailable_rows) + "</ul>" if unavailable_rows else "<p>当前顶层指标均可评估。</p>")
        + "</div>"
    )

    counts = {
        "status_counts": _status_counts_text(business),
        "total_cost_usd": _indicator_text(business, "total_cost_usd"),
        "total_weight_kg": _indicator_text(business, "total_weight_kg"),
        "total_quantity": _indicator_text(business, "total_quantity"),
        "on_time_shipments": _indicator_text(business, "on_time_shipments"),
        "late_shipments": _indicator_text(business, "late_shipments"),
        "late_avg_delay_days": _indicator_text(business, "late_avg_delay_days"),
    }
    summary_rows = []
    for key in ("status_counts", "on_time_shipments", "late_shipments", "late_avg_delay_days",
                "total_cost_usd", "total_weight_kg", "total_quantity"):
        if key in missing_inputs:
            summary_rows.append(
                f"<tr><td>{esc(INDICATOR_LABELS.get(key, key))}</td><td>不可评估（缺少："
                f"{esc('、'.join(FIELD_LABELS.get(f, f) for f in missing_inputs[key]))}）</td></tr>"
            )
        else:
            summary_rows.append(f"<tr><td>{esc(INDICATOR_LABELS.get(key, key))}</td><td class='num'>{esc(counts[key])}</td></tr>")

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>部分字段运单分析报告 · data-quality-copilot</title>
<style>{BASE_CSS}{EXTRA_CSS}</style>
</head>
<body>
<div class="page">
  <header class="masthead">
    <div class="brand">
      <div class="brand-mark"></div>
      <div><div class="brand-name">DATA QUALITY <span>COPILOT</span></div>
      <span class="brand-sub">部分字段运单分析 · 只算能算的，缺口明确标出</span></div>
    </div>
    <div class="masthead-meta">报告生成 {esc(generated)}<br>输入文件 {esc(source_name)} · v{esc(meta.get('version', '0.6.0'))} · 模式 partial</div>
  </header>

  <section class="hero hero-partial">
    <div class="hero-copy">
      <p class="eyebrow">Partial shipment schema × Data quality</p>
      <h1>缺字段，<br>不挡分析。</h1>
      <p class="hero-lead">只对当前出现的运单字段执行确定性清洗和校验；缺失的字段不会被补造，依赖它们的业务指标会被明确标记为“不可评估”。这份报告不是“不完整版本”，而是对当前数据边界的一次诚实检查。</p>
      <div class="hero-tags"><span class="hero-tag">部分运单字段</span><span class="hero-tag">缺失字段不补造</span><span class="hero-tag">可评估性标记</span><span class="hero-tag">离线可复现</span></div>
    </div>
    <div class="hero-score">
      {svg_quality_ring(score, "清洗后质量分", "ringPartial")}
      <div class="hero-note">总分只按当前可评估的维度加权；一致性没有适用检查时不纳入总分。</div>
    </div>
  </section>

  {gate_banner_html(profile)}

  <section class="kpi-grid kpi-wide" aria-label="关键数字">
    <div class="kpi"><span>分析就绪运单</span><b>{int(clean_q.get('rows', 0)):,}</b><small>清洗后保留的行数</small></div>
    <div class="kpi"><span>已识别运单字段</span><b>{len(available)}<span style="font-size:16px;color:var(--muted)"> / 18</span></b><small>缺失 {len(missing)} 个标准字段</small></div>
    <div class="kpi"><span>人工复核队列</span><b>{int(cleaning.get('quarantined', 0)):,}</b><small>仅按可评估规则隔离</small></div>
    <div class="kpi"><span>质量分变化</span><b>{float(raw_q.get('overall') or 0):.1f} → {float(clean_q.get('overall') or 0):.1f}</b><small>原始 → 清洗后</small></div>
  </section>

  <section class="section" id="coverage">
    <div class="section-head"><span class="num">01</span><h2>字段覆盖</h2><span class="note">先看清有什么、缺什么</span></div>
    <div class="analysis"><p>{esc(_quality_summary(profile))}</p></div>
    <div class="field-grid">
      <div class="field-card"><h3>当前可用字段（{len(available)}）</h3><p>下面这些字段参与了清洗、校验和可用指标计算。</p><div class="chips">{_fields_html(available)}</div></div>
      <div class="field-card"><h3>缺失的标准字段（{len(missing)}）</h3><p>不补造、不推断；依赖它们的指标在业务区明确标记。</p><div class="chips">{_fields_html(missing, 'missing')}</div></div>
    </div>
    {mapping_html}
  </section>

  <section class="section" id="quality">
    <div class="section-head"><span class="num">02</span><h2>质量维度</h2><span class="note">按可用字段评分，权重按维度归一化</span></div>
    <div class="q-grid">
      {_component_card(clean_q, 'completeness')}
      {_component_card(clean_q, 'validity')}
      {_component_card(clean_q, 'uniqueness')}
      {_component_card(clean_q, 'consistency')}
    </div>
    <div class="panel"><div class="panel-head"><h3>原始表规则命中</h3><span>仅列出当前字段可触发的规则</span></div>{_rule_table(raw_q)}</div>
  </section>

  <section class="section" id="business">
    <div class="section-head"><span class="num">03</span><h2>可用业务指标</h2><span class="note">只计算有输入支撑的指标</span></div>
    <div class="indicator-grid">{indicator_cards}</div>
    {unavailable_html}
    <div class="grid-2" style="display:grid;grid-template-columns:1fr 1fr;gap:14px">
      <div class="panel"><div class="panel-head"><h3>月度表现</h3><span>order_date × status</span></div>{_monthly_table(business)}</div>
      <div class="panel"><div class="panel-head"><h3>供应商准时率</h3><span>vendor_name × status</span></div>{_vendors_table(business)}</div>
    </div>
    <div class="panel" style="margin-top:14px"><div class="panel-head"><h3>其他指标</h3><span>按可用输入计算</span></div>
      <div class="table-wrap"><table><thead><tr><th>指标</th><th class="num">值</th></tr></thead>
      <tbody>{''.join(summary_rows)}</tbody></table></div>
    </div>
    <div class="panel" style="margin-top:14px"><div class="panel-head"><h3>延误原因</h3><span>仅对已交付且晚于承诺日期的运单</span></div>{_delay_reasons_html(business)}</div>
  </section>

  <section class="section" id="cleaning">
    <div class="section-head"><span class="num">04</span><h2>清洗与隔离</h2><span class="note">每一条处理都可复核</span></div>
    <div class="panel">
      <div class="panel-head"><h3>处理摘要</h3><span>规则只作用于当前字段</span></div>
      <div class="table-wrap"><table><thead><tr><th>项目</th><th class="num">数量 / 值</th></tr></thead><tbody>
        <tr><td>输入行数</td><td class="num">{int(cleaning.get('rows_in', 0)):,}</td></tr>
        <tr><td>去重后行数</td><td class="num">{int(cleaning.get('rows_after_dedupe', 0)):,}</td></tr>
        <tr><td>分析就绪行数</td><td class="num">{int(cleaning.get('rows_out', 0)):,}</td></tr>
        <tr><td>人工复核队列</td><td class="num">{int(cleaning.get('quarantined', 0)):,}</td></tr>
        <tr><td>完全重复行删除</td><td class="num">{int(cleaning.get('exact_duplicates_removed', 0)):,}</td></tr>
      </tbody></table></div>
    </div>
  </section>

  <footer class="footer">
    <span>数据来源：{esc(note)}</span>
    <span>部分模式不会推断缺失字段、跨表关系或业务值；分享前请按数据分级做脱敏与授权检查。</span>
  </footer>
</div>
</body>
</html>"""


def render_partial_markdown(profile: Dict[str, Any]) -> str:
    meta = profile["meta"]
    dataset = profile["dataset"]
    raw_q, clean_q = profile["quality"]["raw"], profile["quality"]["clean"]
    business = profile["business"]
    cleaning = profile["cleaning"]
    available, missing = profile["available_fields"], profile["missing_fields"]
    missing_inputs = business.get("missing_inputs", {})
    lines: List[str] = []
    lines.append("# 部分字段运单分析报告")
    lines.append("")
    lines.append(f"- 生成时间：{_local_time(meta.get('generated_at', ''))}")
    lines.append(f"- 输入文件：`{dataset.get('name', '')}` · v{meta.get('version', '0.6.0')} · 模式 partial")
    lines.append(f"- 数据来源：{_dataset_note(profile)}")
    lines.append("")
    lines.extend(gate_markdown_lines(profile))
    lines.append("## 字段覆盖")
    lines.append("")
    lines.append(f"- 可用字段（{len(available)}）：" + "、".join(FIELD_LABELS.get(f, f) for f in available))
    lines.append(f"- 缺失字段（{len(missing)}）：" + "、".join(FIELD_LABELS.get(f, f) for f in missing))
    lines.append("")
    lines.append("## 质量维度（清洗后）")
    lines.append("")
    lines.append("| 维度 | 分数 | 口径 |")
    lines.append("|---|---:|---|")
    for key in ("completeness", "validity", "uniqueness", "consistency"):
        value = clean_q.get(key)
        basis = (clean_q.get("basis") or {}).get(key, "")
        lines.append(f"| {COMPONENT_LABELS[key]} | {'不可评估' if value is None else pct(value, 1)} | {basis} |")
    lines.append("")
    lines.append(f"- 质量总分：{clean_q.get('overall', 0):.1f} / 100（原始表 {raw_q.get('overall', 0):.1f}）")
    lines.append(f"- 分析就绪行数：{cleaning.get('rows_out', 0):,}；人工复核队列：{cleaning.get('quarantined', 0):,}")
    lines.append("")
    lines.append("## 可用业务指标")
    lines.append("")
    lines.append("| 指标 | 值 |")
    lines.append("|---|---:|")
    for key in ("total_shipments", "delivered_shipments", "on_time_shipments", "on_time_rate",
                "late_shipments", "late_avg_delay_days", "avg_lead_time_days", "total_cost_usd",
                "total_weight_kg", "total_quantity"):
        if key in missing_inputs:
            value_txt = "不可评估（缺少 " + "、".join(FIELD_LABELS.get(f, f) for f in missing_inputs[key]) + "）"
        elif key == "on_time_rate":
            value_txt = "—" if business.get(key) is None else pct(business[key], 1)
        else:
            value_txt = _indicator_text(business, key)
        lines.append(f"| {INDICATOR_LABELS.get(key, key)} | {value_txt} |")
    lines.append("")
    if business.get("unavailable_indicators"):
        lines.append("### 不可评估指标")
        lines.append("")
        for key in business["unavailable_indicators"]:
            missing_txt = "、".join(FIELD_LABELS.get(f, f) for f in missing_inputs.get(key, []))
            lines.append(f"- {INDICATOR_LABELS.get(key, key)}：缺少 {missing_txt}")
        lines.append("")
    lines.append("## 月度与供应商")
    lines.append("")
    lines.append("### 月度表现")
    lines.append("")
    if business.get("monthly"):
        lines.append("| 月份 | 已交付 | 准时率 | 平均周期（天） |")
        lines.append("|---|---:|---:|---:|")
        for row in business["monthly"]:
            rate = row.get("on_time_rate")
            lead = row.get("avg_lead_time_days")
            lines.append(
                f"| {row.get('month', '—')} | {int(row.get('delivered', 0)):,} | "
                f"{'—' if rate is None else pct(rate, 1)} | {'—' if lead is None else fnum(lead, 2)} |"
            )
    else:
        lines.append("当前字段无法生成月度表（需要 status 与 order_date）。")
    lines.append("")
    lines.append("### 供应商准时率")
    lines.append("")
    if business.get("vendors"):
        lines.append("| 供应商 | 已交付 | 准时 | 准时率 |")
        lines.append("|---|---:|---:|---:|")
        for row in business["vendors"]:
            rate = row.get("on_time_rate")
            on_time = row.get("on_time")
            lines.append(
                f"| {row.get('vendor', '—')} | {int(row.get('delivered', 0)):,} | "
                f"{'—' if on_time is None else f'{int(on_time):,}'} | {'—' if rate is None else pct(rate, 1)} |"
            )
    else:
        lines.append("当前字段无法生成供应商表（需要 vendor_name 与 status）。")
    lines.append("")
    lines.append("### 延误原因")
    lines.append("")
    reasons = business.get("delay_reasons")
    if reasons is None:
        lines.append("当前字段无法判断延误原因（需要 delay_reason、status、delivery_date、promised_date）。")
    elif not reasons:
        lines.append("已交付运单里没有可用的延误原因记录。")
    else:
        lines.append("| 原因 | 运单数 |")
        lines.append("|---|---:|")
        for item in reasons:
            lines.append(f"| {item.get('reason', '')} | {int(item.get('count', 0)):,} |")
    lines.append("")
    lines.append("> 部分模式只使用当前可用字段，不补造缺失字段、不推断业务值。"
                 "分享前请按数据分级做脱敏与授权检查。")
    lines.append("")
    return "\n".join(lines)
