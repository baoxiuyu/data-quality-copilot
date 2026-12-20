"""HTML and Markdown reports for multiplex network dataset validation."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

from .contract_report import gate_banner_html, gate_markdown_lines
from .reporting import CSS as BASE_CSS
from .reporting import _local_time, esc, svg_quality_ring

SEVERITY_LABELS = {"error": "错误", "warning": "警告", "info": "提示"}
SEVERITY_CLASS = {"error": "high", "warning": "medium", "info": "info"}
STATUS_LABELS = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}
STATUS_CLASS = {"pass": "info", "warn": "medium", "fail": "high"}

EXTRA_CSS = r"""
.hero-network { grid-template-columns: 1.5fr .65fr; }
.hero-network .hero-score { justify-content: flex-end; }
.hero-network .ring { width: min(230px, 100%); }
.hero-network .hero-note { max-width: 340px; }
.kpi-wide { margin-top: -17px; }
.finding.error .finding-tag { background: #F1C3B5; color: #7A2B1E; }
.check-table td:first-child { font-family: Consolas, "SFMono-Regular", Menlo, monospace; font-size: 11px; }
.status { display: inline-block; border-radius: 999px; padding: 3px 8px; font-size: 10px; line-height: 1.5; font-weight: 800; letter-spacing: .02em; }
.status.pass { color: #184B43; background: var(--teal-soft); }
.status.warn { color: #6C4B17; background: #F2DEBC; }
.status.fail { color: #7A2B1E; background: #F1C3B5; }
.line-bar { display: inline-block; height: 7px; border-radius: 999px; background: var(--orange); opacity: .72; vertical-align: middle; margin-right: 8px; }
.muted-small { color: var(--muted); font-size: 12px; line-height: 1.75; }
.file-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 20px; }
.file-row { display: flex; justify-content: space-between; gap: 12px; border-top: 1px solid var(--line); padding: 8px 0; font-size: 12px; }
.file-row code { font-family: Consolas, "SFMono-Regular", Menlo, monospace; font-size: 11px; overflow-wrap: anywhere; }
.section .table-wrap { overflow-x: auto; }
.stat-lines { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; margin: 14px 0 0; }
.stat-box { background: #F4EEE2; border-radius: 14px; padding: 13px 16px; }
.stat-box span { display: block; color: var(--muted); font-size: 11px; letter-spacing: .05em; }
.stat-box b { display: block; margin-top: 5px; font-family: Georgia, "Times New Roman", serif; font-size: 24px; }
.stat-box small { display: block; margin-top: 3px; color: var(--muted); font-size: 10px; }
@media (max-width: 900px) {
  .hero-network { grid-template-columns: 1fr; }
  .hero-network .hero-score { justify-content: flex-start; }
  .file-grid, .stat-lines { grid-template-columns: 1fr; }
}
@media print {
  .hero-network { background: #10201D !important; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .panel, .finding, .kpi { break-inside: avoid; box-shadow: none; }
}
"""


def _issue_counts(profile: Mapping[str, Any]) -> Dict[str, int]:
    counts = profile["summary"].get("issue_counts", {})
    return {key: int(counts.get(key, 0)) for key in ("error", "warning", "info")}


def _summary_sentence(profile: Mapping[str, Any]) -> str:
    s = profile["summary"]
    counts = _issue_counts(profile)
    parts = [
        f"扫描到 {s['nodes']:,} 个站点、{s['raw_lines']} 条线路和 {s['raw_edges']:,} 条原始线路边；",
        f"多重网络 {s['multiplex_edges']:,} 条边，覆盖 {profile['multiplex'].get('nodes_covered', 0)} 个节点；",
        f"中断摘要 {s['disruptions']} 条，匹配到 {s['disruption_files']} 个中断图文件、共 {s['disruption_edges']:,} 条边。",
    ]
    if counts["error"] == 0:
        parts.append("结构性/引用性检查全部通过。")
    else:
        parts.append(f"发现 {counts['error']} 个需要修复的错误（节点、线路、边或文件对应关系）。")
    if counts["warning"]:
        parts.append(f"另有 {counts['warning']} 条业务确认告警，需人工判断是否接受。")
    else:
        parts.append("没有告警。")
    return "".join(parts)


def _issue_card(issue: Mapping[str, Any]) -> str:
    severity = str(issue.get("severity", "info"))
    css_class = "error" if severity == "error" else "medium" if severity == "warning" else "info"
    where = str(issue.get("file") or "")
    if issue.get("row"):
        where += f":{issue['row']}"
    if issue.get("entity"):
        where += f" · {issue['entity']}"
    return (
        f"<div class='finding {css_class}'><span class='finding-tag'>{esc(SEVERITY_LABELS.get(severity, severity))}</span>"
        f"<h3><code>{esc(issue.get('code', ''))}</code></h3>"
        f"<p>{esc(issue.get('message', ''))}</p>"
        + (f"<p class='muted-small'>位置：{esc(where)}</p>" if where else "")
        + (
            f"<p class='muted-small'>建议：{esc(issue.get('recommendation', ''))}</p>"
            if issue.get("recommendation")
            else ""
        )
        + "</div>"
    )


def _issues_table(issues: Sequence[Mapping[str, Any]]) -> str:
    if not issues:
        return "<p class='muted'>没有发现问题。</p>"
    rows = []
    for item in issues:
        severity = str(item.get("severity", "info"))
        location = str(item.get("file") or "—")
        if item.get("row"):
            location += f":{item['row']}"
        rows.append(
            "<tr>"
            f"<td><span class='badge {SEVERITY_CLASS.get(severity, 'info')}'>{esc(SEVERITY_LABELS.get(severity, severity))}</span></td>"
            f"<td><code>{esc(item.get('code', ''))}</code></td>"
            f"<td>{esc(location)}</td>"
            f"<td>{esc(item.get('message', ''))}</td>"
            f"<td>{esc(item.get('recommendation', '') or '—')}</td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap'><table><thead><tr><th>级别</th><th>代码</th><th>位置</th>"
        "<th>问题</th><th>建议</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def _checks_table(checks: Sequence[Mapping[str, Any]]) -> str:
    rows = []
    for check in checks:
        status = str(check.get("status", "pass"))
        rows.append(
            "<tr>"
            f"<td>{esc(check.get('id', ''))}</td>"
            f"<td>{esc(check.get('label', ''))}</td>"
            f"<td><span class='status {status}'>{STATUS_LABELS.get(status, status)}</span></td>"
            f"<td>{esc(check.get('detail', ''))}</td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap'><table class='check-table'><thead><tr>"
        "<th>检查 ID</th><th>检查项</th><th>结果</th><th>说明</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def _lines_table(profile: Mapping[str, Any]) -> str:
    line_counts = profile.get("raw_edges", {}).get("line_counts", {})
    if not line_counts:
        return "<p class='muted'>没有可展示的原始线路边表。</p>"
    maximum = max(line_counts.values()) or 1
    rows = []
    for line, count in line_counts.items():
        width = max(4, int(120 * count / maximum))
        rows.append(
            "<tr>"
            f"<td><code>{esc(line)}</code></td>"
            f"<td class='num'>{count:,}</td>"
            f"<td><span class='line-bar' style='width:{width}px'></span></td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap'><table><thead><tr><th>线路</th><th class='num'>原始边数</th><th>分布</th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def _file_rows(profile: Mapping[str, Any]) -> List[str]:
    files = profile.get("files", {})
    hashes = profile.get("source_hashes", {})
    labels = {
        "nodes": "节点表",
        "layers": "聚合层清单",
        "raw_edges": "原始线路边表",
        "multiplex": "多重网络边表",
        "summary": "中断摘要",
        "disruptions_dir": "中断图目录",
    }
    rows = []
    for key in ("nodes", "layers", "raw_edges", "multiplex", "summary", "disruptions_dir"):
        value = files.get(key)
        name = Path(value).name if value else "未找到"
        digest = hashes.get(Path(value).name) if value else None
        rows.append(
            "<div class='file-row'>"
            f"<div><span style='color:var(--muted)'>{esc(labels[key])}</span><br><code>{esc(name)}</code></div>"
            f"<div style='text-align:right;color:var(--muted);font-size:11px'>{'已读取' if value else '缺失'}"
            + (f"<br><code>{esc(digest[:16])}…</code>" if digest else "")
            + "</div></div>"
        )
    return rows


def _source_note(profile: Mapping[str, Any]) -> str:
    dataset = profile.get("dataset", {})
    network_profile = profile.get("network_profile", {})
    return dataset.get("note") or (
        "Multiplex network validator：对节点表、层清单、原始边表、多重网络和中断场景做结构与引用完整性检查。"
        f" profile: {network_profile.get('name', 'generic')} v{network_profile.get('version', '')}."
    )


def render_network_html(profile: Mapping[str, Any]) -> str:
    meta = profile["meta"]
    dataset = profile["dataset"]
    summary = profile["summary"]
    issues = profile["issues"]
    checks = profile["checks"]
    counts = _issue_counts(profile)
    score = float(summary.get("quality_score") or 0)
    top_issues = issues[:4]
    more_issues = issues[4:]
    source_name = dataset.get("name", "network-dataset")
    generated = _local_time(meta.get("generated_at", ""))
    note = _source_note(profile)
    issue_cards = "".join(_issue_card(issue) for issue in top_issues)
    if not issue_cards:
        issue_cards = (
            "<div class='finding info'><span class='finding-tag'>观察</span>"
            "<h3>没有发现结构性问题</h3><p>仍需结合业务确认节点/线路命名、权重口径和中断场景解释。</p></div>"
        )
    more_html = ""
    if more_issues:
        more_html = (
            "<details class='issues-more'><summary>展开其余 "
            f"{len(more_issues)} 个问题</summary>{_issues_table(more_issues)}</details>"
        )
    files_html = "".join(_file_rows(profile))
    stat = profile.get("disruptions", {}).get("summary", {})
    file_stat = profile.get("disruptions", {}).get("files", {})
    mux = profile.get("multiplex", {})
    stats_html = f"""
      <div class='stat-lines'>
        <div class='stat-box'><span>节点坐标范围</span><b>{profile.get('nodes', {}).get('lat_range') or '—'}</b><small>纬度；经度 {profile.get('nodes', {}).get('lon_range') or '—'}</small></div>
        <div class='stat-box'><span>多重网络层边数</span><b>{esc(', '.join(f'{k}: {v}' for k, v in (mux.get('layers') or {}).items()) or '—')}</b><small>层 ID：边数；权重 {mux.get('min_weight', '—')}–{mux.get('max_weight', '—')}</small></div>
        <div class='stat-box'><span>中断摘要百分比</span><b>{stat.get('frequency_min', '—')} – {stat.get('frequency_max', '—')}</b><small>FREQUENCY%；DAMAGED_NODES% {stat.get('damaged_min', '—')} – {stat.get('damaged_max', '—')}</small></div>
        <div class='stat-box'><span>中断文件边数</span><b>{file_stat.get('min_edges', '—')} – {file_stat.get('max_edges', '—')}</b><small>每文件；合计 {int(summary.get('disruption_edges', 0)):,} 条</small></div>
      </div>
    """
    recs = [
        ("先处理 error", "错误来自节点、边、文件对应等硬约束；修复前不要直接拿这份数据算拓扑指标或训练模型。"),
        ("warning 要写业务结论", "例如摘要中 DISR338 的 wimbledon→wimbledon：确认是站内中断还是录入错误，并把判断写进数据说明。"),
        ("保留 profile 与契约", "把期望节点数、线路清单、坐标范围和中断数量固定为 profile/contract；每次数据更新都重新跑同一套检查。"),
        ("接入调度", "用 scripts/scheduled_check.py 把 network 检查放到每日任务；失败时写 JSONL 日志并推送告警（如 webhook）。"),
    ]
    recs_html = "".join(
        f"<li><span class='rec-num'>{index:02d}</span><div><h3>{esc(title)}</h3><p>{esc(body)}</p></div></li>"
        for index, (title, body) in enumerate(recs, start=1)
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>多层交通网络数据体检报告 · data-quality-copilot</title>
<style>{BASE_CSS}{EXTRA_CSS}</style>
</head>
<body>
<div class="page">
  <header class="masthead">
    <div class="brand">
      <div class="brand-mark"></div>
      <div><div class="brand-name">DATA QUALITY <span>COPILOT</span></div>
      <span class="brand-sub">多层交通网络数据体检 · 可复现的数据治理演示</span></div>
    </div>
    <div class="masthead-meta">报告生成 {esc(generated)}<br>输入目录 {esc(source_name)} · v{esc(meta.get('version', '0.6.0'))} · 模式 network</div>
  </header>

  <section class="hero hero-network">
    <div class="hero-copy">
      <p class="eyebrow">Multiplex network × Referential integrity</p>
      <h1>先把节点接对，<br>再谈拓扑。</h1>
      <p class="hero-lead">把交通网络数据集当作有约束的图来校验：节点 ID/标签是否唯一，原始边表的站点与线路是否都在清单里，多重网络和 325 个中断场景是否引用同一套节点编号，摘要与图文件是否一一对应。不是只看 CSV 有没有空值。</p>
      <div class="hero-tags"><span class="hero-tag">节点 / 线路 / 多重边</span><span class="hero-tag">中断摘要与图文件</span><span class="hero-tag">数据 profile 期望</span><span class="hero-tag">可复现校验</span></div>
    </div>
    <div class="hero-score">
      {svg_quality_ring(score, "网络质量分", "ringNetwork")}
      <div class="hero-note">质量分 = 100 − 8×错误 − 2×警告；结构性/引用性错误优先于统计指标。</div>
    </div>
  </section>

  {gate_banner_html(profile)}

  <section class="kpi-grid kpi-wide" aria-label="关键数字">
    <div class="kpi"><span>节点</span><b>{int(summary.get('nodes', 0)):,}</b><small>ID {int(profile.get('nodes', {}).get('unique_ids', 0)):,} 个唯一值 · 标签 {int(profile.get('nodes', {}).get('unique_labels', 0)):,} 个</small></div>
    <div class="kpi"><span>原始线路边</span><b>{int(summary.get('raw_edges', 0)):,}</b><small>{int(summary.get('raw_lines', 0))} 条线路 · 覆盖 {int(profile.get('raw_edges', {}).get('nodes_covered', 0)):,} 个站点</small></div>
    <div class="kpi"><span>多重网络边</span><b>{int(summary.get('multiplex_edges', 0)):,}</b><small>{int(summary.get('aggregated_layers', 0))} 个聚合层 · 覆盖 {int(mux.get('nodes_covered', 0)):,} 个节点</small></div>
    <div class="kpi"><span>中断场景</span><b>{int(summary.get('disruptions', 0)):,}</b><small>{int(summary.get('disruption_files', 0)):,} 个图文件匹配 · {int(summary.get('disruption_edges', 0)):,} 条边</small></div>
  </section>

  <section class="section" id="summary">
    <div class="section-head"><span class="num">01</span><h2>体检结论</h2><span class="note">先看结构与引用，再看业务解释</span></div>
    <div class="analysis"><p>{esc(_summary_sentence(profile))}</p></div>
    <div class="finding-grid">{issue_cards}</div>
    {more_html}
  </section>

  <section class="section" id="checks">
    <div class="section-head"><span class="num">02</span><h2>检查项</h2><span class="note">PASS {summary.get('checks', {}).get('pass', 0)} · WARN {summary.get('checks', {}).get('warn', 0)} · FAIL {summary.get('checks', {}).get('fail', 0)}</span></div>
    <div class="panel">{_checks_table(checks)}</div>
  </section>

  <section class="section" id="structure">
    <div class="section-head"><span class="num">03</span><h2>网络结构快照</h2><span class="note">节点 · 多重边 · 中断摘要</span></div>
    <div class="panel"><div class="panel-head"><h3>网络统计</h3><span>来自文件的实际计数</span></div>{stats_html}</div>
  </section>

  <section class="section" id="lines">
    <div class="section-head"><span class="num">04</span><h2>线路分布</h2><span class="note">原始边表 · {int(summary.get('raw_lines', 0))} 条线路</span></div>
    <div class="panel">{_lines_table(profile)}</div>
  </section>

  <section class="section" id="files">
    <div class="section-head"><span class="num">05</span><h2>文件与指纹</h2><span class="note">数据来自本地只读扫描</span></div>
    <div class="panel"><div class="file-grid">{files_html}</div></div>
  </section>

  <section class="section" id="actions">
    <div class="section-head"><span class="num">06</span><h2>建议动作</h2><span class="note">把一次检查变成可重复的门禁</span></div>
    <ul class="recs">{recs_html}</ul>
  </section>

  <footer class="footer">
    <span>数据来源：{esc(note)}</span>
    <span>本报告只做数据质量与引用完整性检查，不验证网络模型/论文结论本身。</span>
  </footer>
</div>
</body>
</html>"""


def render_network_markdown(profile: Mapping[str, Any]) -> str:
    meta = profile["meta"]
    dataset = profile["dataset"]
    summary = profile["summary"]
    issues = profile["issues"]
    checks = profile["checks"]
    lines: List[str] = ["# 多层交通网络数据体检报告", ""]
    lines.append(f"- 生成时间：{_local_time(meta.get('generated_at', ''))}")
    lines.append(f"- 输入目录：`{dataset.get('name', '')}` · v{meta.get('version', '0.6.0')} · 模式 network")
    lines.append(f"- 数据来源：{_source_note(profile)}")
    lines.append("")
    lines.extend(gate_markdown_lines(profile))
    lines.append("## 结论")
    lines.append("")
    lines.append(_summary_sentence(profile))
    lines.append("")
    lines.append("| 指标 | 数值 |")
    lines.append("|---|---:|")
    lines.append(f"| 节点 | {int(summary.get('nodes', 0)):,} |")
    lines.append(f"| 原始线路边 | {int(summary.get('raw_edges', 0)):,} |")
    lines.append(f"| 线路数 | {int(summary.get('raw_lines', 0))} |")
    lines.append(f"| 聚合层 | {int(summary.get('aggregated_layers', 0))} |")
    lines.append(f"| 多重网络边 | {int(summary.get('multiplex_edges', 0)):,} |")
    lines.append(f"| 中断摘要 | {int(summary.get('disruptions', 0)):,} |")
    lines.append(f"| 匹配中断图文件 | {int(summary.get('disruption_files', 0)):,} |")
    lines.append(f"| 中断边合计 | {int(summary.get('disruption_edges', 0)):,} |")
    lines.append(f"| 网络质量分 | {float(summary.get('quality_score', 0)):.1f} / 100 |")
    lines.append("")
    lines.append("## 检查项")
    lines.append("")
    lines.append("| 检查 ID | 检查项 | 结果 | 说明 |")
    lines.append("|---|---|---|---|")
    for check in checks:
        lines.append(
            f"| `{check.get('id', '')}` | {check.get('label', '')} | {STATUS_LABELS.get(check.get('status', 'pass'), check.get('status', ''))} | {check.get('detail', '')} |"
        )
    lines.append("")
    lines.append("## 问题清单")
    lines.append("")
    if issues:
        lines.append("| 级别 | 代码 | 位置 | 问题 | 建议 |")
        lines.append("|---|---|---|---|---|")
        for issue in issues:
            location = str(issue.get("file") or "—")
            if issue.get("row"):
                location += f":{issue['row']}"
            lines.append(
                f"| {SEVERITY_LABELS.get(issue.get('severity', 'info'), issue.get('severity', ''))} | `{issue.get('code', '')}` | "
                f"{location} | {str(issue.get('message', '')).replace('|', '\\|')} | "
                f"{str(issue.get('recommendation', '') or '—').replace('|', '\\|')} |"
            )
    else:
        lines.append("未发现结构性问题。")
    lines.append("")
    lines.append("## 线路分布")
    lines.append("")
    lines.append("| 线路 | 原始边数 |")
    lines.append("|---|---:|")
    for line, count in profile.get("raw_edges", {}).get("line_counts", {}).items():
        lines.append(f"| `{line}` | {count:,} |")
    lines.append("")
    lines.append("> 本报告只检查数据质量与引用完整性，不验证网络模型/论文结论本身。")
    lines.append("")
    return "\n".join(lines)
