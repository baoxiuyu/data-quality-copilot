"""HTML and Markdown rendering for the schema-free CSV profiler."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Sequence

from .contract_report import gate_banner_html, gate_markdown_lines
from .reporting import CSS as BASE_CSS
from .reporting import _local_time, esc, fnum, svg_quality_ring

TYPE_LABELS = {
    "numeric": "数值",
    "date": "日期",
    "text": "文本",
    "empty": "全空",
}
SEVERITY_LABELS = {
    "high": "重要",
    "medium": "关注",
    "low": "提示",
    "info": "观察",
}
FLAG_LABELS = {
    "empty": "整列为空",
    "mostly_missing": "缺失 ≥50%",
    "has_missing": "有缺失",
    "constant": "常量列",
    "invalid_numeric": "含非数值内容",
    "invalid_date": "含无效日期",
    "all_unique": "全部唯一",
    "high_cardinality": "高基数",
}

EXTRA_CSS = r"""
.hero-generic { grid-template-columns: 1.45fr .7fr; }
.hero-generic .hero-score { justify-content: flex-end; }
.hero-generic .ring { width: min(236px, 100%); }
.hero-generic .hero-note { max-width: 310px; }
.kpi-wide { margin-top: -17px; }
.type-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 16px; }
.type-card { background: #F4EEE2; border-radius: 14px; padding: 14px 16px; }
.type-card span { display: block; color: var(--muted); font-size: 11px; letter-spacing: .05em; }
.type-card b { display: block; margin-top: 5px; font-family: Georgia, "Times New Roman", serif; font-size: 26px; }
.type-card small { display: block; margin-top: 3px; color: var(--muted); font-size: 10px; }
.badge { display: inline-block; border-radius: 999px; padding: 3px 8px; font-size: 10px; line-height: 1.5; font-weight: 700; letter-spacing: .02em; }
.badge.high { color: #7A2B1E; background: #F1C3B5; }
.badge.medium { color: #6C4B17; background: #F2DEBC; }
.badge.low { color: #184B43; background: var(--teal-soft); }
.badge.info { color: #4B5A55; background: #E4E8E2; }
.badge.type { color: #194A42; background: var(--teal-soft); }
.badge.type.date { color: #5C3F16; background: #F2DEBC; }
.badge.type.text { color: #4B5A55; background: #E4E8E2; }
.badge.type.empty { color: #7A2B1E; background: #F1C3B5; }
.flags { color: var(--muted); font-size: 11px; }
.issue-detail { margin: 0; font-size: 13px; color: var(--muted); line-height: 1.7; }
.issue-rec { margin: 8px 0 0; font-size: 12px; color: var(--teal); line-height: 1.65; }
.issues-more { border: 0; background: transparent; padding: 0; box-shadow: none; }
.issues-more .table-wrap { background: rgba(255,255,255,.2); }
.recs li h3 { margin: 0 0 5px; font-size: 14px; }
.recs li p { margin: 0; font-size: 12.5px; color: var(--muted); line-height: 1.7; }
.static-note { color: var(--muted); font-size: 12px; line-height: 1.8; }
.small-muted { color: var(--muted); font-size: 11px; }
.column-name { font-family: Consolas, "SFMono-Regular", Menlo, monospace; font-size: 11px; font-weight: 700; }
.top-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 14px; }
@media (max-width: 900px) {
  .hero-generic { grid-template-columns: 1fr; }
  .hero-generic .hero-score { justify-content: flex-start; }
  .type-grid { grid-template-columns: repeat(2, 1fr); }
  .top-grid { grid-template-columns: 1fr; }
}
@media (max-width: 560px) {
  .type-grid { grid-template-columns: 1fr 1fr; }
  .kpi-grid { grid-template-columns: 1fr 1fr; }
}
@media print {
  .hero-generic { background: #10201D !important; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .panel, .finding, .kpi, .type-card { break-inside: avoid; box-shadow: none; }
}
"""


def _issue_counts(profile: Dict[str, Any]) -> Dict[str, int]:
    counts = profile["summary"].get("issue_counts", {})
    return {key: int(counts.get(key, 0)) for key in ("high", "medium", "low", "info")}


def _summary_sentence(profile: Dict[str, Any]) -> str:
    s = profile["summary"]
    if s["rows"] == 0:
        return (
            f"文件解析出 {s['columns']} 列，但没有数据行。下面的列级结果仅描述表头，"
            "不能据此判断数据质量。"
        )
    counts = _issue_counts(profile)
    type_counts = s.get("type_counts", {})
    sentence = (
        f"共 {s['rows']:,} 行 × {s['columns']} 列；缺失单元格 {s['missing_pct'] * 100:.1f}%，"
        f"完全重复行 {s['duplicate_pct'] * 100:.1f}%。"
        f"列类型推断为：数值 {type_counts.get('numeric', 0)} 列、日期 {type_counts.get('date', 0)} 列、"
        f"文本 {type_counts.get('text', 0)} 列、全空 {type_counts.get('empty', 0)} 列。"
    )
    if counts["high"] or counts["medium"]:
        sentence += (
            f"检出 {counts['high']} 个高优先级、{counts['medium']} 个中优先级问题，"
            "建议先确认表里“缺什么、重不重、哪些列不是业务数值”。"
        )
    else:
        sentence += "没有发现明显的结构性问题，仍建议结合业务口径复核。"
    return sentence


def _issue_card(issue: Dict[str, Any]) -> str:
    severity = str(issue.get("severity", "info"))
    label = SEVERITY_LABELS.get(severity, severity)
    css_class = severity if severity in ("high", "medium", "info") else "info"
    return (
        f"<div class='finding {css_class}'><span class='finding-tag'>{esc(label)}</span>"
        f"<h3>{esc(issue.get('title', ''))}</h3>"
        f"<p class='issue-detail'>{esc(issue.get('detail', ''))}</p>"
        f"<p class='issue-rec'>建议：{esc(issue.get('recommendation', ''))}</p></div>"
    )


def _badge_type(kind: str) -> str:
    label = TYPE_LABELS.get(kind, kind)
    return f"<span class='badge type {esc(kind)}'>{esc(label)}</span>"


def _badge_severity(kind: str) -> str:
    label = SEVERITY_LABELS.get(kind, kind)
    css_class = kind if kind in ("high", "medium", "low", "info") else "info"
    return f"<span class='badge {css_class}'>{esc(label)}</span>"


def _flags_html(flags: Sequence[str]) -> str:
    if not flags:
        return "—"
    return " ".join(
        f"<span class='badge {'high' if flag in ('empty', 'invalid_numeric', 'invalid_date') else 'info'}'>{esc(FLAG_LABELS.get(flag, flag))}</span>"
        for flag in flags
    )


def _column_table(columns: Sequence[Dict[str, Any]]) -> str:
    rows: List[str] = []
    for col in columns:
        valid = col.get("type_valid_pct")
        valid_txt = "—" if valid is None else f"{valid * 100:.1f}%"
        missing_pct = col.get("missing_pct")
        missing_txt = "—" if missing_pct is None else f"{missing_pct * 100:.1f}%"
        rows.append(
            "<tr>"
            f"<td><span class='column-name'>{esc(col.get('name', ''))}</span></td>"
            f"<td>{_badge_type(col.get('inferred_type', 'text'))}</td>"
            f"<td class='num'>{int(col.get('non_missing', 0)):,}</td>"
            f"<td class='num'>{int(col.get('missing', 0)):,}</td>"
            f"<td class='num'>{missing_txt}</td>"
            f"<td class='num'>{int(col.get('unique', 0)):,}</td>"
            f"<td class='num'>{valid_txt}</td>"
            f"<td class='flags'>{_flags_html(col.get('flags', []))}</td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap'><table><thead><tr>"
        "<th>字段</th><th>推断类型</th><th class='num'>非空</th><th class='num'>缺失</th>"
        "<th class='num'>缺失率</th><th class='num'>唯一值</th><th class='num'>类型可解析</th><th>标记</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>"
    )


def _numeric_table(columns: Sequence[Dict[str, Any]]) -> str:
    numeric = [col for col in columns if col.get("inferred_type") == "numeric" and col.get("stats")]
    if not numeric:
        return "<p class='muted'>没有识别出数值列。</p>"
    rows: List[str] = []
    for col in numeric:
        st = col["stats"]
        rows.append(
            "<tr>"
            f"<td><span class='column-name'>{esc(col['name'])}</span></td>"
            f"<td class='num'>{int(st.get('valid', 0)):,}</td>"
            f"<td class='num'>{int(st.get('invalid', 0)):,}</td>"
            f"<td class='num'>{fnum(st.get('min'))}</td>"
            f"<td class='num'>{fnum(st.get('p25'))}</td>"
            f"<td class='num'>{fnum(st.get('median'))}</td>"
            f"<td class='num'>{fnum(st.get('mean'))}</td>"
            f"<td class='num'>{fnum(st.get('p75'))}</td>"
            f"<td class='num'>{fnum(st.get('max'))}</td>"
            f"<td class='num'>{int(st.get('negatives', 0)):,}</td>"
            f"<td class='num'>{int(st.get('outliers', 0)):,}</td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap'><table><thead><tr>"
        "<th>字段</th><th class='num'>有效</th><th class='num'>无效</th>"
        "<th class='num'>最小</th><th class='num'>P25</th><th class='num'>中位</th>"
        "<th class='num'>均值</th><th class='num'>P75</th><th class='num'>最大</th>"
        "<th class='num'>负值</th><th class='num'>离群点</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>"
        "<p class='small-muted' style='margin:10px 0 0'>离群点按 1.5×IQR 规则统计；它只是分布信号，不等于错误。</p>"
    )


def _date_table(columns: Sequence[Dict[str, Any]]) -> str:
    dates = [col for col in columns if col.get("inferred_type") == "date" and col.get("date")]
    if not dates:
        return "<p class='muted'>没有识别出日期列。</p>"
    rows: List[str] = []
    for col in dates:
        st = col["date"]
        rows.append(
            "<tr>"
            f"<td><span class='column-name'>{esc(col['name'])}</span></td>"
            f"<td class='num'>{int(st.get('valid', 0)):,}</td>"
            f"<td class='num'>{int(st.get('invalid', 0)):,}</td>"
            f"<td>{esc(st.get('min') or '—')}</td>"
            f"<td>{esc(st.get('max') or '—')}</td>"
            f"<td class='num'>{int(st.get('span_days') or 0):,}</td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap'><table><thead><tr>"
        "<th>字段</th><th class='num'>可解析</th><th class='num'>无法解析</th>"
        "<th>最早</th><th>最晚</th><th class='num'>跨度（天）</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>"
        "<p class='small-muted' style='margin:10px 0 0'>日期解析采用启发式（pandas mixed）；"
        "日月顺序、时区和边界值需要按业务规则人工确认。</p>"
    )


def _top_values_html(columns: Sequence[Dict[str, Any]]) -> str:
    cards: List[str] = []
    for col in columns:
        top = col.get("top_values") or []
        if not top:
            continue
        rows = "".join(
            f"<tr><td>{esc(item.get('value', ''))}</td><td class='num'>{int(item.get('count', 0)):,}</td></tr>"
            for item in top
        )
        cards.append(
            "<div class='panel'>"
            f"<div class='panel-head'><h3><span class='column-name'>{esc(col['name'])}</span></h3>"
            f"<span>{int(col.get('unique', 0))} 个不同取值</span></div>"
            "<div class='table-wrap'><table><thead><tr><th>取值</th><th class='num'>行数</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div></div>"
        )
        if len(cards) >= 6:
            break
    if not cards:
        return "<p class='muted'>没有低基数的文本列可展示。</p>"
    return "<div class='top-grid'>" + "".join(cards) + "</div>"


def _issues_table(issues: Sequence[Dict[str, Any]]) -> str:
    rows = "".join(
        "<tr>"
        f"<td>{_badge_severity(str(item.get('severity', 'info')))}</td>"
        f"<td>{esc(item.get('column') or '—')}</td>"
        f"<td>{esc(item.get('title', ''))}</td>"
        f"<td>{esc(item.get('detail', ''))}</td>"
        "</tr>"
        for item in issues
    )
    return (
        "<div class='table-wrap'><table><thead><tr>"
        "<th>级别</th><th>列</th><th>问题</th><th>证据</th>"
        "</tr></thead><tbody>" + rows + "</tbody></table></div>"
    )


def _delimiter_label(value: Any) -> str:
    labels = {
        ",": "逗号", ";": "分号", "\t": "Tab", "|": "竖线",
        "xlsx": "Excel", "\\s+": "空白分隔", r"\s+": "空白分隔", None: "自动",
    }
    return labels.get(value, str(value))


def _dataset_note(profile: Dict[str, Any]) -> str:
    return (
        profile.get("dataset", {}).get("note")
        or "通用 CSV 体检：未预设业务 schema；类型推断为启发式。"
    )


def render_generic_html(profile: Dict[str, Any]) -> str:
    meta = profile["meta"]
    dataset = profile["dataset"]
    summary = profile["summary"]
    columns = profile["columns"]
    issues = profile["issues"]
    counts = _issue_counts(profile)
    score = float(summary.get("hygiene_score") or 0)
    top_issues = issues[:6]
    more_issues = issues[6:]
    source_name = dataset.get("name", "unnamed.csv")
    generated = _local_time(meta.get("generated_at", ""))
    note = _dataset_note(profile)

    issue_cards = "".join(_issue_card(issue) for issue in top_issues)
    if not issue_cards:
        issue_cards = "<div class='finding info'><span class='finding-tag'>观察</span><h3>未发现明显结构性问题</h3><p>仍建议结合业务定义确认字段含义与口径。</p></div>"
    more_html = ""
    if more_issues:
        more_html = (
            "<details class='issues-more'><summary>展开其余 "
            f"{len(more_issues)} 个问题</summary>{_issues_table(more_issues)}</details>"
        )

    top_values_html = _top_values_html(columns)

    recs = [
        ("先把缺失当业务问题问清楚", "对缺失率高的列确认：是业务上不需要、未采集，还是导出失败？在定义明确前不要自动填 0 或“未知”。"),
        ("重复行不能只看几何相等", "当前检测的是去空白后的完全重复行；真实主键（订单号、客户号）要在业务规则里定义，通用模式不会替你猜。"),
        ("先统一单位和格式再算指标", "数值列中的货币、单位、千分位和括号负数，以及日期列的格式/时区，应该先映射再计算，并把映射口径写进数据字典。"),
        ("通用体检不等于业务规则", "如果要做准时率、成本差异、供应商评分等指标，请加业务 schema 与规则包（本项目的 shipment 模式是一个例子）。"),
    ]
    recs_html = "".join(
        f"<li><span class='rec-num'>{index:02d}</span><div><h3>{esc(title)}</h3><p>{esc(body)}</p></div></li>"
        for index, (title, body) in enumerate(recs, start=1)
    )

    kpi_extra = ""
    if summary.get("empty_rows"):
        kpi_extra = f" · 含 {int(summary['empty_rows']):,} 行全空"

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>通用 CSV 数据体检报告 · data-quality-copilot</title>
<style>{BASE_CSS}{EXTRA_CSS}</style>
</head>
<body>
<div class="page">
  <header class="masthead">
    <div class="brand">
      <div class="brand-mark"></div>
      <div><div class="brand-name">DATA QUALITY <span>COPILOT</span></div>
      <span class="brand-sub">通用 CSV 数据体检 · 可复现的数据治理演示</span></div>
    </div>
    <div class="masthead-meta">报告生成 {esc(generated)}<br>输入文件 {esc(source_name)} · v{esc(meta.get('version', '0.6.0'))} · 编码 {esc(dataset.get('encoding') or '未记录')} · 分隔符 {esc(_delimiter_label(dataset.get('delimiter')))}</div>
  </header>

  <section class="hero hero-generic">
    <div class="hero-copy">
      <p class="eyebrow">Schema-free profiling × Data quality</p>
      <h1>先体检，<br>再清洗。</h1>
      <p class="hero-lead">不预设业务 schema，先看清一张任意 CSV 的结构：列类型、缺失、重复、分布与异常。通用模式只报告证据，不替业务猜规则；运单规则包在检测到完整字段时可自动切换。</p>
      <div class="hero-tags"><span class="hero-tag">任意 CSV</span><span class="hero-tag">自动识别分隔符与编码</span><span class="hero-tag">列类型启发式</span><span class="hero-tag">离线可复现</span></div>
    </div>
    <div class="hero-score">
      {svg_quality_ring(score, "数据卫生分", "ringGeneric")}
      <div class="hero-note">结构启发式：完整性 50% · 唯一性 20% · 类型可解析 30%；无数值/日期列时按 70/30 重标</div>
    </div>
  </section>

  {gate_banner_html(profile)}

  <section class="kpi-grid kpi-wide" aria-label="关键数字">
    <div class="kpi"><span>数据行</span><b>{int(summary.get('rows', 0)):,}</b><small>{int(summary.get('complete_rows', 0)):,} 行无缺失{kpi_extra}</small></div>
    <div class="kpi"><span>列数</span><b>{int(summary.get('columns', 0)):,}</b><small>数值 {summary.get('type_counts', {}).get('numeric', 0)} · 日期 {summary.get('type_counts', {}).get('date', 0)} · 文本 {summary.get('type_counts', {}).get('text', 0)}</small></div>
    <div class="kpi"><span>缺失单元格</span><b>{summary.get('missing_pct', 0) * 100:.1f}%</b><small>{int(summary.get('missing_cells', 0)):,} / {int(summary.get('cells', 0)):,} 格 · {int(summary.get('rows_with_missing', 0)):,} 行有缺失</small></div>
    <div class="kpi"><span>完全重复行</span><b>{summary.get('duplicate_pct', 0) * 100:.1f}%</b><small>{int(summary.get('duplicate_rows', 0)):,} 行 · 去重后 {int(summary.get('rows_after_dedupe', 0)):,} 行</small></div>
  </section>

  <section class="section" id="summary">
    <div class="section-head"><span class="num">01</span><h2>体检结论</h2><span class="note">先看结构，再看业务</span></div>
    <div class="analysis"><p>{esc(_summary_sentence(profile))}</p></div>
    <div class="finding-grid">{issue_cards}</div>
    {more_html}
  </section>

  <section class="section" id="columns">
    <div class="section-head"><span class="num">02</span><h2>列级体检</h2><span class="note">缺失 · 唯一值 · 推断类型</span></div>
    <div class="type-grid">
      <div class="type-card"><span>数值列</span><b>{summary.get('type_counts', {}).get('numeric', 0)}</b><small>可解析 ≥80%</small></div>
      <div class="type-card"><span>日期列</span><b>{summary.get('type_counts', {}).get('date', 0)}</b><small>含年份/日期线索</small></div>
      <div class="type-card"><span>文本列</span><b>{summary.get('type_counts', {}).get('text', 0)}</b><small>其余列</small></div>
      <div class="type-card"><span>全空列</span><b>{summary.get('type_counts', {}).get('empty', 0)}</b><small>整列没有非空值</small></div>
    </div>
    <div class="panel">{_column_table(columns)}</div>
  </section>

  <section class="section" id="numbers">
    <div class="section-head"><span class="num">03</span><h2>数值与日期</h2><span class="note">分布 ≠ 对错</span></div>
    <div class="two-col">
      <div class="panel"><div class="panel-head"><h3>数值列</h3><span>只统计可解析的值</span></div>{_numeric_table(columns)}</div>
      <div class="panel"><div class="panel-head"><h3>日期列</h3><span>解析失败不猜值</span></div>{_date_table(columns)}</div>
    </div>
  </section>

  <section class="section" id="top-values">
    <div class="section-head"><span class="num">04</span><h2>高频取值</h2><span class="note">低基数文本列 · 最多 6 列</span></div>
    {top_values_html}
  </section>

  <section class="section" id="actions">
    <div class="section-head"><span class="num">05</span><h2>建议动作</h2><span class="note">先确认口径，再动手清洗</span></div>
    <ul class="recs">{recs_html}</ul>
  </section>

  <footer class="footer">
    <span>数据来源：{esc(note)}</span>
    <span>通用模式不推断业务主键、跨表关系或行业口径；分享前请按数据分级做脱敏与授权检查。</span>
  </footer>
</div>
</body>
</html>"""


def render_generic_markdown(profile: Dict[str, Any]) -> str:
    meta = profile["meta"]
    dataset = profile["dataset"]
    summary = profile["summary"]
    columns = profile["columns"]
    issues = profile["issues"]
    lines: List[str] = []
    lines.append("# 通用 CSV 数据体检报告")
    lines.append("")
    lines.append(f"- 生成时间：{_local_time(meta.get('generated_at', ''))}")
    lines.append(
        f"- 输入文件：`{dataset.get('name', '')}` · 编码 {dataset.get('encoding') or '未记录'} · "
        f"分隔符 {_delimiter_label(dataset.get('delimiter'))} · v{meta.get('version', '0.6.0')}"
    )
    lines.append(f"- 数据来源：{_dataset_note(profile)}")
    lines.append("")
    lines.extend(gate_markdown_lines(profile))
    lines.append("## 概览")
    lines.append("")
    lines.append("| 指标 | 数值 |")
    lines.append("|---|---:|")
    lines.append(f"| 行数 | {int(summary.get('rows', 0)):,} |")
    lines.append(f"| 列数 | {int(summary.get('columns', 0)):,} |")
    lines.append(f"| 缺失单元格 | {int(summary.get('missing_cells', 0)):,}（{summary.get('missing_pct', 0) * 100:.1f}%） |")
    lines.append(f"| 完全重复行 | {int(summary.get('duplicate_rows', 0)):,}（{summary.get('duplicate_pct', 0) * 100:.1f}%） |")
    lines.append(f"| 无缺失行数 | {int(summary.get('complete_rows', 0)):,} |")
    lines.append(f"| 数据卫生分（启发式） | {float(summary.get('hygiene_score') or 0):.1f} / 100 |")
    lines.append("")
    lines.append(_summary_sentence(profile))
    lines.append("")
    lines.append("## 列级体检")
    lines.append("")
    lines.append("| 字段 | 推断类型 | 非空 | 缺失 | 缺失率 | 唯一值 | 类型可解析 | 标记 |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---|")
    for col in columns:
        valid = col.get("type_valid_pct")
        valid_txt = "—" if valid is None else f"{valid * 100:.1f}%"
        flags = "、".join(FLAG_LABELS.get(flag, flag) for flag in col.get("flags", [])) or "—"
        lines.append(
            f"| `{col.get('name', '')}` | {TYPE_LABELS.get(col.get('inferred_type', 'text'), col.get('inferred_type', 'text'))} | "
            f"{int(col.get('non_missing', 0)):,} | {int(col.get('missing', 0)):,} | {col.get('missing_pct', 0) * 100:.1f}% | "
            f"{int(col.get('unique', 0)):,} | {valid_txt} | {flags} |"
        )
    lines.append("")
    lines.append("## 数值列")
    lines.append("")
    numeric = [col for col in columns if col.get("inferred_type") == "numeric" and col.get("stats")]
    if numeric:
        lines.append("| 字段 | 有效 | 无效 | 最小 | 中位 | 均值 | 最大 | 负值 | 离群点 |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
        for col in numeric:
            st = col["stats"]
            lines.append(
                f"| `{col['name']}` | {int(st.get('valid', 0)):,} | {int(st.get('invalid', 0)):,} | "
                f"{fnum(st.get('min'))} | {fnum(st.get('median'))} | {fnum(st.get('mean'))} | {fnum(st.get('max'))} | "
                f"{int(st.get('negatives', 0)):,} | {int(st.get('outliers', 0)):,} |"
            )
    else:
        lines.append("没有识别出数值列。")
    lines.append("")
    lines.append("## 日期列")
    lines.append("")
    dates = [col for col in columns if col.get("inferred_type") == "date" and col.get("date")]
    if dates:
        lines.append("| 字段 | 可解析 | 无法解析 | 最早 | 最晚 | 跨度（天） |")
        lines.append("|---|---:|---:|---|---|---:|")
        for col in dates:
            st = col["date"]
            lines.append(
                f"| `{col['name']}` | {int(st.get('valid', 0)):,} | {int(st.get('invalid', 0)):,} | "
                f"{st.get('min') or '—'} | {st.get('max') or '—'} | {int(st.get('span_days') or 0):,} |"
            )
    else:
        lines.append("没有识别出日期列。")
    lines.append("")
    lines.append("## 高频取值")
    lines.append("")
    shown = 0
    for col in columns:
        top = col.get("top_values") or []
        if not top:
            continue
        shown += 1
        if shown > 6:
            break
        lines.append(f"### `{col['name']}`")
        lines.append("")
        lines.append("| 取值 | 行数 |")
        lines.append("|---|---:|")
        for item in top:
            lines.append(f"| {str(item.get('value', '')).replace('|', '\\|')} | {int(item.get('count', 0)):,} |")
        lines.append("")
    if not shown:
        lines.append("没有低基数的文本列可展示。")
        lines.append("")
    lines.append("## 问题清单")
    lines.append("")
    if issues:
        lines.append("| 级别 | 字段 | 问题 | 证据 |")
        lines.append("|---|---|---|---|")
        for item in issues:
            title = str(item.get("title", "")).replace("|", "\\|")
            detail = str(item.get("detail", "")).replace("|", "\\|")
            lines.append(
                f"| {SEVERITY_LABELS.get(str(item.get('severity')), str(item.get('severity')))} | "
                f"{item.get('column') or '—'} | {title} | {detail} |"
            )
    else:
        lines.append("未发现明显的结构性问题。")
    lines.append("")
    lines.append("> 通用模式只报告结构性与分布性证据，不推断业务主键、不补业务值、不做跨表关联。"
                 "报告可能包含列内取值，分享前请按数据分级做脱敏与授权检查。")
    lines.append("")
    return "\n".join(lines)
