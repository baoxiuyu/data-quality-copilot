"""HTML and Markdown reports for the schema-driven generic graph validator."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

from .contract_report import gate_banner_html, gate_markdown_lines
from .network_reporting import EXTRA_CSS as NETWORK_EXTRA_CSS
from .reporting import CSS as BASE_CSS
from .reporting import _local_time, esc, svg_quality_ring

SEVERITY_LABELS = {"error": "错误", "warning": "警告", "info": "提示"}
SEVERITY_CLASS = {"error": "high", "warning": "medium", "info": "info"}
STATUS_LABELS = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "skip": "N/A"}
STATUS_CLASS = {"pass": "info", "warn": "medium", "fail": "high", "skip": "info"}

EXTRA_CSS = r"""
.hero-graph { grid-template-columns: 1.5fr .65fr; }
.hero-graph .hero-score { justify-content: flex-end; }
.hero-graph .ring { width: min(230px, 100%); }
.hero-graph .hero-note { max-width: 360px; }
.edge-table td:first-child { font-family: Consolas, "SFMono-Regular", Menlo, monospace; font-size: 11px; }
@media (max-width: 900px) {
  .hero-graph { grid-template-columns: 1fr; }
  .hero-graph .hero-score { justify-content: flex-start; }
}
"""


def _issue_counts(profile: Mapping[str, Any]) -> Dict[str, int]:
    counts = profile["summary"].get("issue_counts", {})
    return {key: int(counts.get(key, 0)) for key in ("error", "warning", "info")}


def _summary_sentence(profile: Mapping[str, Any]) -> str:
    s = profile["summary"]
    counts = _issue_counts(profile)
    edge_tables = s.get("edge_tables", 0)
    parts = [
        f"扫描到 {s.get('nodes', 0):,} 个节点、{s.get('edges', 0):,} 条边（{edge_tables} 个关系表）；",
    ]
    if s.get("node_table_present"):
        parts.append(f"节点表 {profile.get('nodes', {}).get('unique_ids', 0):,} 个唯一 ID；")
    else:
        parts.append("未提供节点表，节点集合由边端点派生；")
    if counts["error"] == 0:
        parts.append("结构/引用检查通过。")
    else:
        parts.append(f"发现 {counts['error']} 个需要修复的错误。")
    if counts["warning"]:
        parts.append(f"另有 {counts['warning']} 个告警需要人工判断。")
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


def _edge_rows(profile: Mapping[str, Any]) -> List[str]:
    rows: List[str] = []
    for edge in profile.get("edges", []):
        weights = edge.get("weights") or {}
        layers = edge.get("layers") or {}
        weight_text = "—"
        if weights.get("checked"):
            weight_text = f"{weights.get('min', 0)} – {weights.get('max', 0)}"
        layer_text = "—"
        if layers.get("checked"):
            layer_text = f"{len(layers.get('values', {}))} 个"
        rows.append(
            "<tr>"
            f"<td><code>{esc(edge.get('name', ''))}</code><br><span class='muted-small'>{esc(Path(edge.get('path', '')).name)}</span></td>"
            f"<td class='num'>{int(edge.get('rows', 0)):,}</td>"
            f"<td class='num'>{int(edge.get('duplicates', 0)):,}</td>"
            f"<td class='num'>{int(edge.get('self_loops', 0)):,}</td>"
            f"<td class='num'>{int(edge.get('unknown_endpoints', 0)):,}</td>"
            f"<td>{esc(weight_text)}</td>"
            f"<td>{esc(layer_text)}</td>"
            "</tr>"
        )
    return rows


def _file_rows(profile: Mapping[str, Any]) -> List[str]:
    hashes = profile.get("source_hashes", {})
    rows = []
    for item in profile.get("files", []):
        path = str(item.get("path", ""))
        digest = hashes.get(path)
        rows.append(
            "<div class='file-row'>"
            f"<div><span style='color:var(--muted)'>{esc(item.get('role', ''))}</span><br><code>{esc(path)}</code></div>"
            f"<div style='text-align:right;color:var(--muted);font-size:11px'>已读取"
            + (f"<br><code>{esc(digest[:16])}…</code>" if digest else "")
            + "</div></div>"
        )
    return rows


def _profile_note(profile: Mapping[str, Any]) -> str:
    spec = profile.get("graph_profile", {})
    note = profile.get("dataset", {}).get("note") or ""
    source = spec.get("source") or ""
    base = "Schema-driven graph validator：按 profile 对节点/边表做主键、引用、重复、自环、权重、层和数量检查。"
    if source:
        base += f" 数据来源：{source}。"
    return (note + " " + base).strip()


def render_graph_html(profile: Mapping[str, Any]) -> str:
    meta = profile["meta"]
    dataset = profile["dataset"]
    summary = profile["summary"]
    issues = profile["issues"]
    checks = profile["checks"]
    score = float(summary.get("quality_score") or 0)
    generated = _local_time(meta.get("generated_at", ""))
    spec = profile.get("graph_profile", {})
    issue_cards = "".join(_issue_card(issue) for issue in issues[:4]) or (
        "<div class='finding info'><span class='finding-tag'>观察</span>"
        "<h3>没有发现结构性问题</h3><p>仍需结合业务确认节点/边的含义、方向、权重口径和采样范围。</p></div>"
    )
    more_issues = issues[4:]
    more_html = ""
    if more_issues:
        more_html = (
            "<details class='issues-more'><summary>展开其余 "
            f"{len(more_issues)} 个问题</summary>{_issues_table(more_issues)}</details>"
        )
    files_html = "".join(_file_rows(profile))
    edge_rows = "".join(_edge_rows(profile))
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>通用图数据体检报告 · data-quality-copilot</title>
<style>{BASE_CSS}{NETWORK_EXTRA_CSS}{EXTRA_CSS}</style>
</head>
<body>
<div class="page">
  <header class="masthead">
    <div class="brand">
      <div class="brand-mark"></div>
      <div><div class="brand-name">DATA QUALITY <span>COPILOT</span></div>
      <span class="brand-sub">通用图数据体检 · schema-driven graph quality</span></div>
    </div>
    <div class="masthead-meta">报告生成 {esc(generated)}<br>输入目录 {esc(dataset.get('name', 'graph-dataset'))} · v{esc(meta.get('version', '0.6.0'))} · 模式 network</div>
  </header>

  <section class="hero hero-graph">
    <div class="hero-copy">
      <p class="eyebrow">Table graph × Referential integrity</p>
      <h1>先把边接对，<br>再谈图。</h1>
      <p class="hero-lead">这份报告按 profile 读取节点表和边表：检查节点 ID 是否唯一、边的 source/target 是否都在节点表中、是否存在重复边或非预期自环，以及权重、关系层、孤立节点和期望数量。它不假设节点是站点，也不要求一定是交通网络。</p>
      <div class="hero-tags"><span class="hero-tag">节点主键 / 引用</span><span class="hero-tag">重复边 / 自环</span><span class="hero-tag">权重 / 层 / 坐标</span><span class="hero-tag">profile 期望数量</span></div>
    </div>
    <div class="hero-score">
      {svg_quality_ring(score, "图数据质量分", "ringGraph")}
      <div class="hero-note">质量分 = 100 − 8×错误 − 2×警告；info 提示（如允许的自环）不扣分。</div>
    </div>
  </section>

  {gate_banner_html(profile)}

  <section class="kpi-grid kpi-wide" aria-label="关键数字">
    <div class="kpi"><span>节点</span><b>{int(summary.get('nodes', 0)):,}</b><small>{'来自节点表' if summary.get('node_table_present') else '由边端点派生'} · 唯一 ID {int(profile.get('nodes', {}).get('unique_ids', 0)):,}</small></div>
    <div class="kpi"><span>边</span><b>{int(summary.get('edges', 0)):,}</b><small>{int(summary.get('edge_tables', 0))} 个关系表</small></div>
    <div class="kpi"><span>重复边 / 自环</span><b>{int(summary.get('duplicate_edges', 0)):,} / {int(summary.get('self_loops', 0)):,}</b><small>重复边会放大度数；自环按 profile 策略处理</small></div>
    <div class="kpi"><span>孤立节点</span><b>{int(summary.get('isolated_nodes', 0)):,}</b><small>{'警告项' if summary.get('isolated_nodes', 0) else '没有或未检查'}</small></div>
  </section>

  <section class="section" id="summary">
    <div class="section-head"><span class="num">01</span><h2>体检结论</h2><span class="note">方向 {('有向图' if spec.get('directed') else '无向图')} · 允许自环：{('是' if spec.get('allow_self_loops') else '否')}</span></div>
    <div class="analysis"><p>{esc(_summary_sentence(profile))}</p></div>
    <div class="finding-grid">{issue_cards}</div>
    {more_html}
  </section>

  <section class="section" id="checks">
    <div class="section-head"><span class="num">02</span><h2>检查项</h2><span class="note">PASS {summary.get('checks', {}).get('pass', 0)} · WARN {summary.get('checks', {}).get('warn', 0)} · FAIL {summary.get('checks', {}).get('fail', 0)} · N/A {summary.get('checks', {}).get('skip', 0)}</span></div>
    <div class="panel">{_checks_table(checks)}</div>
  </section>

  <section class="section" id="edges">
    <div class="section-head"><span class="num">03</span><h2>关系表快照</h2><span class="note">profile 声明的关系表</span></div>
    <div class="panel">
      <div class="table-wrap"><table class="edge-table"><thead><tr><th>关系表</th><th class="num">行数</th><th class="num">重复边</th><th class="num">自环</th><th class="num">未知端点</th><th>权重范围</th><th>关系层</th></tr></thead>
      <tbody>{edge_rows or '<tr><td colspan="7">没有成功读取的关系表。</td></tr>'}</tbody></table></div>
    </div>
  </section>

  <section class="section" id="files">
    <div class="section-head"><span class="num">04</span><h2>文件与指纹</h2><span class="note">数据来自本地只读扫描</span></div>
    <div class="panel"><div class="file-grid">{files_html}</div></div>
  </section>

  <section class="section" id="actions">
    <div class="section-head"><span class="num">05</span><h2>怎么继续用这份结果</h2><span class="note">从一次性体检到可重复门禁</span></div>
    <ul class="recs">
      <li><span class="rec-num">01</span><div><h3>先修 error，再谈图指标</h3><p>未知端点、重复边、自环策略和权重/层问题会直接影响度、路径和中心性；修复前不要用这份数据做图分析或训练。</p></div></li>
      <li><span class="rec-num">02</span><div><h3>把 schema 和期望数量写进 profile</h3><p>换数据源通常只需要改 profile 的列映射、是否无表头、边表列表和期望节点/边数；校验逻辑不用重写。</p></div></li>
      <li><span class="rec-num">03</span><div><h3>用契约门禁和调度固化</h3><p>在 network 契约里设置 <code>min_network_score</code> / <code>max_network_errors</code>，再用 <code>scripts/scheduled_check.py</code> 定时运行并保留 JSONL 日志。</p></div></li>
    </ul>
  </section>

  <footer class="footer">
    <span>数据来源：{esc(_profile_note(profile))}</span>
    <span>本报告只做数据质量与引用完整性检查，不验证网络模型或论文结论本身。</span>
  </footer>
</div>
</body>
</html>"""


def render_graph_markdown(profile: Mapping[str, Any]) -> str:
    meta = profile["meta"]
    dataset = profile["dataset"]
    summary = profile["summary"]
    issues = profile["issues"]
    checks = profile["checks"]
    spec = profile.get("graph_profile", {})
    lines: List[str] = ["# 通用图数据体检报告", ""]
    lines.append(f"- 生成时间：{_local_time(meta.get('generated_at', ''))}")
    lines.append(f"- 输入目录：`{dataset.get('name', '')}` · v{meta.get('version', '0.6.0')} · 模式 network · layout table-graph")
    lines.append(f"- 数据来源：{_profile_note(profile)}")
    lines.append(f"- 图方向：{'有向' if spec.get('directed') else '无向'} · 允许自环：{'是' if spec.get('allow_self_loops') else '否'}")
    lines.append("")
    lines.extend(gate_markdown_lines(profile))
    lines.append("## 结论")
    lines.append("")
    lines.append(_summary_sentence(profile))
    lines.append("")
    lines.append("| 指标 | 数值 |")
    lines.append("|---|---:|")
    lines.append(f"| 节点 | {int(summary.get('nodes', 0)):,} |")
    lines.append(f"| 边 | {int(summary.get('edges', 0)):,} |")
    lines.append(f"| 关系表 | {int(summary.get('edge_tables', 0))} |")
    lines.append(f"| 重复边 | {int(summary.get('duplicate_edges', 0)):,} |")
    lines.append(f"| 自环 | {int(summary.get('self_loops', 0)):,} |")
    lines.append(f"| 孤立节点 | {int(summary.get('isolated_nodes', 0)):,} |")
    lines.append(f"| 图数据质量分 | {float(summary.get('quality_score', 0)):.1f} / 100 |")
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
    lines.append("## 关系表")
    lines.append("")
    lines.append("| 关系表 | 行数 | 重复边 | 自环 | 未知端点 | 权重范围 | 关系层 |")
    lines.append("|---|---:|---:|---:|---:|---|---|")
    for edge in profile.get("edges", []):
        weights = edge.get("weights") or {}
        layers = edge.get("layers") or {}
        weight_text = f"{weights.get('min', 0)} – {weights.get('max', 0)}" if weights.get("checked") else "—"
        layer_text = f"{len(layers.get('values', {}))} 个" if layers.get("checked") else "—"
        lines.append(
            f"| `{edge.get('name', '')}` | {int(edge.get('rows', 0)):,} | {int(edge.get('duplicates', 0)):,} | "
            f"{int(edge.get('self_loops', 0)):,} | {int(edge.get('unknown_endpoints', 0)):,} | {weight_text} | {layer_text} |"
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
    lines.append("## 文件")
    lines.append("")
    for item in profile.get("files", []):
        lines.append(f"- `{item.get('path', '')}`（{item.get('role', '')}）")
    lines.append("")
    lines.append("> 本报告只做数据质量与引用完整性检查，不验证网络模型或论文结论本身。")
    lines.append("")
    return "\n".join(lines)
