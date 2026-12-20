"""Self-contained HTML + Markdown report rendering (no external assets/JS)."""
from __future__ import annotations

import datetime as _dt
import html
from typing import Any, Dict, Iterable, List, Tuple

from .contract_report import gate_banner_html, gate_markdown_lines

COMPONENTS = [
    ("completeness", "完整性", "35%"),
    ("validity", "有效性", "25%"),
    ("uniqueness", "唯一性", "20%"),
    ("consistency", "一致性", "20%"),
]


def _local_time(value: Any) -> str:
    """Render an ISO timestamp in the reader's local timezone, with a clear label."""
    try:
        moment = _dt.datetime.fromisoformat(str(value))
        if moment.tzinfo is not None:
            moment = moment.astimezone()
        return moment.strftime("%Y-%m-%d %H:%M") + "（本地时间）"
    except ValueError:
        return str(value)

RULE_LABELS = {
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

SEVERITY_LABELS = {"high": "重要", "medium": "关注", "low": "提示", "info": "观察"}

MISSING_COL_LABELS = {
    "shipment_id": "运单号",
    "booking_id": "订舱号",
    "order_date": "下单日期",
    "ship_date": "发运日期",
    "promised_date": "承诺日期",
    "customer_id": "客户 ID",
    "vendor_id": "供应商 ID",
    "vendor_name": "供应商",
    "origin_country": "始发国家/地区",
    "destination_country": "目的国家/地区",
    "status": "状态",
    "quantity": "件数",
    "weight_kg": "重量 (kg)",
    "cost_usd": "成本 (USD)",
}


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def pct(value: Any, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{float(value) * 100:.{digits}f}%"


def fnum(value: Any, digits: int = 1) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):,.{digits}f}"
    except (TypeError, ValueError):
        return esc(value)


def short(value: Any, limit: int) -> str:
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _llm_label(profile: Dict[str, Any]) -> Tuple[str, str]:
    llm = profile.get("meta", {}).get("llm", {}) or {}
    engine = llm.get("engine", "offline-template")
    mode = llm.get("mode", "offline")
    if engine == "llm":
        return f"LLM 叙述 · {llm.get('model', 'unknown model')}", mode
    label = "离线模板 · 未调用外部 LLM"
    if llm.get("fallback_reason"):
        label += f"（自动回退：{llm['fallback_reason']}）"
    return label, mode


# ---------------------------------------------------------------------------
# Inline SVG charts
# ---------------------------------------------------------------------------
def svg_quality_ring(score: float, label: str, grad_id: str, accent: str = "#E88048") -> str:
    score = max(0.0, min(100.0, float(score)))
    radius = 92
    circumference = 2 * 3.141592653589793 * radius
    dash = circumference * (1 - score / 100)
    return f"""
<svg class="ring" viewBox="0 0 230 230" role="img" aria-label="{esc(label)} {score:.1f} 分">
  <defs>
    <linearGradient id="{esc(grad_id)}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{accent}"/>
      <stop offset="1" stop-color="#F4C27A"/>
    </linearGradient>
  </defs>
  <circle cx="115" cy="115" r="{radius}" fill="none" stroke="rgba(255,255,255,.13)" stroke-width="10"/>
  <circle cx="115" cy="115" r="{radius}" fill="none" stroke="url(#{esc(grad_id)})" stroke-width="12"
          stroke-linecap="round" stroke-dasharray="{circumference:.2f}" stroke-dashoffset="{dash:.2f}"
          transform="rotate(-90 115 115)"/>
  <text x="115" y="112" text-anchor="middle" class="ring-number">{score:.1f}</text>
  <text x="115" y="138" text-anchor="middle" class="ring-label">{esc(label)}</text>
</svg>"""


def svg_missing_chart(raw_missing: Dict[str, int], clean_missing: Dict[str, int]) -> str:
    items = [(k, int(raw_missing.get(k, 0)), int(clean_missing.get(k, 0))) for k in MISSING_COL_LABELS]
    items = [x for x in items if x[1] > 0 or x[2] > 0]
    items.sort(key=lambda x: (-x[1], x[0]))
    items = items[:8]
    if not items:
        return '<div class="empty-chart">原始表的必填字段没有空值。清洗后的表同样保持零缺失。</div>'
    max_value = max(1, max(x[1] for x in items))
    w, left, bar_w, row_h, top = 760, 150, 430, 58, 38
    h = top + row_h * len(items) + 22
    parts = [
        f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="必填字段缺失数量：清洗前与清洗后">',
        f'<text x="0" y="18" class="chart-title">必填字段缺失数量 · 清洗前 / 清洗后</text>',
        f'<line x1="{left}" y1="{top - 8}" x2="{left}" y2="{h - 24}" stroke="rgba(15,31,28,.16)" stroke-width="1"/>',
    ]
    for i, (col, raw, clean) in enumerate(items):
        y = top + i * row_h
        raw_w = 0 if raw <= 0 else max(3.0, raw / max_value * bar_w)
        clean_w = 0 if clean <= 0 else max(3.0, clean / max_value * bar_w)
        label = MISSING_COL_LABELS.get(col, col)
        parts.append(f'<text x="{left - 12}" y="{y + 15}" text-anchor="end" class="chart-label">{esc(label)}</text>')
        parts.append(f'<rect x="{left}" y="{y}" width="{raw_w:.1f}" height="13" rx="3" fill="#D96E3A" opacity=".88"/>')
        parts.append(f'<rect x="{left}" y="{y + 17}" width="{clean_w:.1f}" height="9" rx="2.5" fill="#2F6A60" opacity=".95"/>')
        parts.append(f'<text x="{left + raw_w + 8}" y="{y + 12}" class="chart-value">{raw}</text>')
        if clean > 0:
            parts.append(f'<text x="{left + clean_w + 8}" y="{y + 26}" class="chart-value small">清洗后 {clean}</text>')
        else:
            parts.append(f'<text x="{left + 8}" y="{y + 26}" class="chart-value small muted">清洗后 0</text>')
    # legend
    lx = left + bar_w - 150
    ly = h - 7
    parts.append(f'<rect x="{lx}" y="{ly - 8}" width="10" height="8" rx="2" fill="#D96E3A"/><text x="{lx + 15}" y="{ly}" class="chart-legend">清洗前</text>')
    parts.append(f'<rect x="{lx + 66}" y="{ly - 8}" width="10" height="8" rx="2" fill="#2F6A60"/><text x="{lx + 81}" y="{ly}" class="chart-legend">清洗后</text>')
    parts.append("</svg>")
    return "".join(parts)


def svg_rule_chart(rule_failures: Dict[str, int]) -> str:
    items = [
        (RULE_LABELS.get(k, k), int(v))
        for k, v in rule_failures.items()
        if int(v) > 0 and k not in {"missing_required_rows"}
    ]
    items.sort(key=lambda x: (-x[1], x[0]))
    items = items[:7]
    if not items:
        return '<div class="empty-chart">原始表没有命中的格式/一致性规则。清洗后的表也没有规则违规。</div>'
    max_value = max(1, max(v for _, v in items))
    w, left, bar_w, row_h, top = 760, 170, 420, 45, 38
    h = top + row_h * len(items) + 26
    parts = [
        f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="非缺失类规则命中行数">',
        '<text x="0" y="18" class="chart-title">非缺失类规则命中行数 · 清洗前</text>',
    ]
    for i, (label, count) in enumerate(items):
        y = top + i * row_h
        bar = max(3.0, count / max_value * bar_w)
        parts.append(f'<text x="{left - 12}" y="{y + 17}" text-anchor="end" class="chart-label">{esc(short(label, 17))}</text>')
        parts.append(f'<rect x="{left}" y="{y + 6}" width="{bar:.1f}" height="16" rx="4" fill="#C48A38" opacity=".88"/>')
        parts.append(f'<text x="{left + bar + 8}" y="{y + 19}" class="chart-value">{count}</text>')
    parts.append("</svg>")
    return "".join(parts)


def svg_monthly_chart(monthly: List[Dict[str, Any]]) -> str:
    if not monthly:
        return '<div class="empty-chart">没有已交付运单，无法绘制月度准时率。</div>'
    w, h = 760, 300
    left, right, top, bottom = 58, 20, 30, 46
    plot_w = w - left - right
    plot_h = h - top - bottom
    rates = [float(m.get("on_time_rate") or 0) for m in monthly]
    low = min(rates) if rates else 0.6
    ymin = max(0, int((low * 100 - 8) // 10) * 10)
    ymin = min(ymin, 80)
    ymax = 100
    max_count = max(1, max(int(m.get("delivered") or 0) for m in monthly))

    def x_at(i: int) -> float:
        if len(monthly) == 1:
            return left + plot_w / 2
        return left + i * plot_w / (len(monthly) - 1)

    def y_at(rate: float) -> float:
        return top + plot_h - (rate * 100 - ymin) / (ymax - ymin) * plot_h

    parts = [
        f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="月度已交付准时率">',
        '<text x="0" y="18" class="chart-title">月度准时率 · 已交付运单（背景柱为当月已交付票数）</text>',
    ]
    # volume bars
    slot = plot_w / max(1, len(monthly))
    for i, m in enumerate(monthly):
        count = int(m.get("delivered") or 0)
        bar_h = (count / max_count) * plot_h * 0.28
        x = left + i * slot + slot * 0.26
        parts.append(f'<rect x="{x:.1f}" y="{top + plot_h - bar_h:.1f}" width="{slot * 0.48:.1f}" height="{bar_h:.1f}" rx="2" fill="rgba(31,95,85,.10)"/>')
    # horizontal grid + y labels
    for frac in (0, 0.25, 0.5, 0.75, 1):
        val = ymin + (ymax - ymin) * frac
        y = top + plot_h - frac * plot_h
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{w - right}" y2="{y:.1f}" stroke="rgba(15,31,28,.10)" stroke-width="1"/>')
        parts.append(f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" class="chart-tick">{val:.0f}%</text>')
    # rate line
    line_points = []
    for i, m in enumerate(monthly):
        rate = float(m.get("on_time_rate") or 0)
        line_points.append(f"{x_at(i):.1f},{y_at(rate):.1f}")
    parts.append(f'<polyline points="{" ".join(line_points)}" fill="none" stroke="#2F6A60" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>')
    for i, m in enumerate(monthly):
        rate = float(m.get("on_time_rate") or 0)
        x, y = x_at(i), y_at(rate)
        label = str(m.get("month") or "")[-2:]
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.2" fill="#F5F0E6" stroke="#D96E3A" stroke-width="2.5"><title>{esc(m.get("month", ""))}: {rate * 100:.1f}%</title></circle>')
        if i % 2 == 0 or len(monthly) <= 8:
            parts.append(f'<text x="{x:.1f}" y="{h - 17}" text-anchor="middle" class="chart-tick">{esc(label)}</text>')
    parts.append("</svg>")
    return "".join(parts)


def svg_vendor_chart(vendors: List[Dict[str, Any]]) -> str:
    items = [v for v in vendors if int(v.get("delivered") or 0) >= 5]
    if not items:
        return '<div class="empty-chart">没有足够的已交付样本用于供应商对比。</div>'
    items = sorted(items, key=lambda v: (float(v.get("on_time_rate") or 0), v.get("vendor", "")))[:8]
    w, left, bar_w, row_h, top = 760, 190, 390, 42, 40
    h = top + row_h * len(items) + 26
    parts = [
        f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="供应商准时率对比">',
        '<text x="0" y="18" class="chart-title">供应商准时率 · 已交付（至少 5 票）</text>',
        f'<line x1="{left}" y1="{top - 8}" x2="{left + bar_w}" y2="{top - 8}" stroke="rgba(15,31,28,.16)"/>',
    ]
    for i, v in enumerate(items):
        rate = float(v.get("on_time_rate") or 0)
        y = top + i * row_h
        width = max(2.0, rate * bar_w)
        color = "#B4513F" if rate < 0.75 else ("#C48A38" if rate < 0.85 else "#2F6A60")
        label = short(v.get("vendor", ""), 21)
        parts.append(f'<text x="{left - 12}" y="{y + 16}" text-anchor="end" class="chart-label">{esc(label)}</text>')
        parts.append(f'<rect x="{left}" y="{y + 5}" width="{width:.1f}" height="14" rx="4" fill="{color}" opacity=".9"><title>{esc(v.get("vendor", ""))}: {rate * 100:.1f}%（{int(v.get("delivered") or 0)} 票）</title></rect>')
        parts.append(f'<text x="{left + width + 8}" y="{y + 17}" class="chart-value">{rate * 100:.1f}%</text>')
    parts.append("</svg>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# HTML building blocks
# ---------------------------------------------------------------------------
def _bars(raw: Dict[str, Any], clean: Dict[str, Any]) -> str:
    rows = []
    for key, label, weight in COMPONENTS:
        r = float(raw.get(key, 0)) * 100
        c = float(clean.get(key, 0)) * 100
        rows.append(
            f"""
            <div class="bar-row">
              <div class="bar-label">{label}<span>{weight}</span></div>
              <div class="bar-track">
                <div class="bar-before" style="width:{r:.1f}%"></div>
                <div class="bar-after" style="width:{c:.1f}%"></div>
              </div>
              <div class="bar-value"><b>{c:.1f}%</b><span>{r:.1f}% → 清洗后</span></div>
            </div>"""
        )
    return "".join(rows)


def _finding_cards(findings: List[Dict[str, Any]]) -> str:
    cards = []
    for item in findings:
        severity = item.get("severity", "info")
        label = SEVERITY_LABELS.get(severity, "观察")
        cards.append(
            f"""
            <article class="finding {esc(severity)}">
              <span class="finding-tag">{esc(label)}</span>
              <h3>{esc(item.get("title", ""))}</h3>
              <p>{esc(item.get("detail", ""))}</p>
            </article>"""
        )
    return "".join(cards)


def _recommendation_list(recommendations: List[Dict[str, Any]]) -> str:
    rows = []
    for i, item in enumerate(recommendations, 1):
        rows.append(
            f"""
            <li>
              <span class="rec-num">{i:02d}</span>
              <div><h3>{esc(item.get("title", ""))}</h3><p>{esc(item.get("detail", ""))}</p></div>
            </li>"""
        )
    return "".join(rows)


def _missing_table(raw_missing: Dict[str, int]) -> str:
    rows = []
    for key, label in MISSING_COL_LABELS.items():
        count = int(raw_missing.get(key, 0))
        rows.append(
            f'<tr><td>{esc(label)}</td><td class="num">{count}</td><td><span class="cell-bar" style="width:{min(100, count * 8)}%"></span></td></tr>'
        )
    return "".join(rows)


def _rules_table(rule_failures: Dict[str, int]) -> str:
    rows = []
    for key, count in sorted(rule_failures.items(), key=lambda kv: (-int(kv[1]), kv[0])):
        if int(count) <= 0 or key == "missing_required_rows":
            continue
        rows.append(f'<tr><td>{esc(RULE_LABELS.get(key, key))}</td><td class="num">{int(count)}</td></tr>')
    return "".join(rows) if rows else '<tr><td colspan="2" class="muted">无命中</td></tr>'


def _monthly_table(monthly: List[Dict[str, Any]]) -> str:
    rows = []
    for m in monthly:
        rows.append(
            f"<tr><td>{esc(m.get('month', ''))}</td><td class=\"num\">{int(m.get('delivered') or 0)}</td>"
            f"<td class=\"num\">{int(m.get('on_time') or 0)}</td><td class=\"num\">{pct(m.get('on_time_rate'))}</td>"
            f"<td class=\"num\">{fnum(m.get('avg_lead_time_days'), 1)}</td></tr>"
        )
    return "".join(rows)


def _vendor_table(vendors: List[Dict[str, Any]]) -> str:
    rows = []
    for v in sorted(vendors, key=lambda x: (float(x.get("on_time_rate") or 0), x.get("vendor", ""))):
        if int(v.get("delivered") or 0) < 5:
            continue
        rows.append(
            f"<tr><td>{esc(v.get('vendor', ''))}</td><td class=\"num\">{int(v.get('delivered') or 0)}</td>"
            f"<td class=\"num\">{pct(v.get('on_time_rate'))}</td></tr>"
        )
    return "".join(rows) if rows else '<tr><td colspan="3" class="muted">没有足够的已交付样本</td></tr>'


CSS = r"""
:root {
  --ink: #0F1F1C;
  --ink-soft: #33433F;
  --paper: #F5F0E6;
  --card: #FBF8F1;
  --line: rgba(15,31,28,.14);
  --orange: #D96E3A;
  --orange-soft: #F1D3BD;
  --teal: #2F6A60;
  --teal-soft: #D8E5DF;
  --gold: #C48A38;
  --red: #B4513F;
  --muted: #6F7974;
  --shadow: 0 18px 40px rgba(15,31,28,.07);
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0; background:
    radial-gradient(circle at 8% -10%, rgba(217,110,58,.16), transparent 32%),
    radial-gradient(circle at 95% 6%, rgba(47,106,96,.15), transparent 28%),
    var(--paper);
  color: var(--ink);
  font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", Arial, sans-serif;
  line-height: 1.65;
  -webkit-font-smoothing: antialiased;
}
.page { max-width: 1160px; margin: 0 auto; padding: 28px 24px 56px; }
.masthead {
  display: flex; justify-content: space-between; align-items: center; gap: 24px;
  padding: 8px 2px 22px; color: var(--ink);
}
.brand { display: flex; align-items: center; gap: 14px; }
.brand-mark {
  width: 38px; height: 38px; border-radius: 12px 4px 12px 4px;
  background: linear-gradient(135deg, var(--orange), #F2B46E);
  box-shadow: inset 0 0 0 1px rgba(255,255,255,.25);
  position: relative; flex: 0 0 auto;
}
.brand-mark::after {
  content: ""; position: absolute; inset: 10px; border: 2px solid rgba(15,31,28,.75);
  border-radius: 50% 50% 50% 4px; transform: rotate(12deg);
}
.brand-name { font-size: 13px; font-weight: 800; letter-spacing: .2em; }
.brand-name span { color: var(--orange); }
.brand-sub { display: block; margin-top: 2px; font-size: 12px; color: var(--muted); letter-spacing: .08em; }
.masthead-meta { text-align: right; font-size: 12px; color: var(--muted); letter-spacing: .05em; line-height: 1.8; }
.hero {
  position: relative; overflow: hidden; display: grid; grid-template-columns: 1.3fr .9fr; gap: 24px;
  background: #10201D; color: #F8F0E3; border-radius: 28px; padding: 46px 48px 42px;
  box-shadow: var(--shadow);
}
.hero::before {
  content: ""; position: absolute; inset: -30% -10% auto auto; width: 540px; height: 540px;
  background: radial-gradient(circle, rgba(217,110,58,.44), transparent 62%);
  filter: blur(2px); pointer-events: none;
}
.hero::after {
  content: ""; position: absolute; left: -80px; bottom: -150px; width: 420px; height: 420px;
  background: radial-gradient(circle, rgba(47,106,96,.55), transparent 65%);
  pointer-events: none;
}
.hero-copy, .hero-score { position: relative; z-index: 1; }
.eyebrow { margin: 0 0 18px; font-size: 11px; font-weight: 800; letter-spacing: .26em; color: #F1A36D; text-transform: uppercase; }
.hero h1 { margin: 0; font-family: "Noto Serif SC", "Songti SC", "SimSun", Georgia, serif; font-weight: 700; font-size: clamp(34px, 4.6vw, 62px); line-height: 1.12; letter-spacing: .02em; color: #F9EFD9; }
.hero-lead { margin: 22px 0 0; max-width: 700px; color: #D9D4C4; font-size: 15px; line-height: 1.9; }
.hero-tags { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 26px; }
.hero-tag { border: 1px solid rgba(248,240,227,.24); color: #E9E3D4; font-size: 11px; letter-spacing: .06em; padding: 6px 11px; border-radius: 999px; background: rgba(255,255,255,.04); }
.hero-score { display: flex; align-items: center; justify-content: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
.score-pair { display: flex; align-items: center; gap: 6px; }
.ring { width: min(232px, 100%); height: auto; overflow: visible; }
.ring-number { fill: #FAF1DE; font-family: Georgia, "Times New Roman", serif; font-size: 49px; font-weight: 700; letter-spacing: -0.02em; }
.ring-label { fill: #C9C5B7; font-size: 12px; letter-spacing: .16em; }
.score-arrow { color: #E6A36F; font-size: 22px; padding: 0 2px; opacity: .8; }
.score-small .ring { width: 158px; }
.score-small .ring-number { font-size: 40px; }
.score-small .ring-label { font-size: 10px; }
.hero-note { flex-basis: 100%; text-align: center; color: #A9B0A6; font-size: 11px; letter-spacing: .08em; margin-top: 6px; }
.kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin: -17px 26px 0; position: relative; z-index: 2; }
.kpi { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 17px 18px 15px; box-shadow: 0 12px 25px rgba(15,31,28,.06); }
.kpi span { display: block; font-size: 11px; color: var(--muted); letter-spacing: .08em; }
.kpi b { display: block; margin-top: 6px; font-size: 28px; line-height: 1; font-family: Georgia, "Times New Roman", serif; color: var(--ink); font-variant-numeric: tabular-nums; }
.kpi small { display: block; margin-top: 7px; font-size: 11px; color: var(--muted); }
.section { padding-top: 44px; }
.section-head { display: flex; align-items: center; gap: 14px; margin-bottom: 18px; }
.section-head .num { font-family: Georgia, serif; font-style: italic; font-size: 20px; color: var(--orange); }
.section-head h2 { margin: 0; font-family: "Noto Serif SC", "Songti SC", "SimSun", Georgia, serif; font-size: 26px; letter-spacing: .03em; }
.section-head .note { margin-left: auto; font-size: 12px; color: var(--muted); letter-spacing: .04em; }
.analysis { display: grid; gap: 12px; margin-bottom: 22px; }
.analysis p { margin: 0; background: var(--card); border-left: 3px solid var(--orange); border-radius: 0 10px 10px 0; padding: 14px 18px; color: var(--ink-soft); font-size: 14.5px; }
.finding-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 14px; }
.finding { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 19px 20px; min-height: 126px; box-shadow: 0 10px 22px rgba(15,31,28,.04); }
.finding-tag { display: inline-block; font-size: 10px; font-weight: 800; letter-spacing: .14em; padding: 4px 8px; border-radius: 4px; margin-bottom: 11px; color: var(--ink); background: var(--teal-soft); }
.finding.high .finding-tag { background: #F1C3B5; color: #7A2B1E; }
.finding.medium .finding-tag { background: #F2DEBC; color: #6C4B17; }
.finding.info .finding-tag { background: var(--teal-soft); color: #184B43; }
.finding h3 { margin: 0 0 7px; font-size: 16px; line-height: 1.45; }
.finding p { margin: 0; font-size: 13px; color: var(--muted); line-height: 1.7; }
.panel { background: var(--card); border: 1px solid var(--line); border-radius: 20px; padding: 23px 24px 21px; box-shadow: 0 10px 22px rgba(15,31,28,.04); }
.two-col { display: grid; grid-template-columns: .88fr 1.12fr; gap: 16px; align-items: start; }
.stack { display: grid; gap: 16px; }
.panel-head { display: flex; justify-content: space-between; align-items: baseline; gap: 16px; margin-bottom: 15px; }
.panel-head h3 { margin: 0; font-size: 16px; letter-spacing: .02em; }
.panel-head span { color: var(--muted); font-size: 11px; }
.bar-row { display: grid; grid-template-columns: 74px 1fr 94px; gap: 12px; align-items: center; margin: 12px 0; }
.bar-label { font-size: 12px; font-weight: 700; }
.bar-label span { display: block; margin-top: 2px; font-size: 10px; font-weight: 400; color: var(--muted); }
.bar-track { position: relative; height: 26px; background: #E8E1D3; border-radius: 6px; overflow: hidden; }
.bar-before, .bar-after { position: absolute; left: 0; height: 10px; border-radius: 0 5px 5px 0; }
.bar-before { top: 2px; background: #B6B1A4; opacity: .85; }
.bar-after { bottom: 2px; background: var(--teal); }
.bar-value { font-size: 11px; text-align: right; color: var(--muted); font-variant-numeric: tabular-nums; }
.bar-value b { display: block; font-size: 15px; color: var(--teal); font-family: Georgia, serif; }
.chart { width: 100%; height: auto; display: block; overflow: visible; }
.chart-title { font-size: 12px; font-weight: 700; fill: var(--ink); letter-spacing: .04em; }
.chart-label { font-size: 12px; fill: var(--ink-soft); }
.chart-value { font-size: 12px; fill: var(--ink); font-weight: 700; font-family: Georgia, serif; }
.chart-value.small { font-size: 10px; font-weight: 400; color: var(--muted); fill: var(--muted); }
.chart-tick { font-size: 10px; fill: var(--muted); }
.chart-legend { font-size: 10px; fill: var(--muted); }
.chart-value.muted { fill: var(--muted); font-weight: 400; font-family: inherit; }
.empty-chart { color: var(--muted); font-size: 13px; padding: 18px 2px 6px; }
.kpi-strip { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 16px; }
.kpi-strip .kpi { background: #F4EEE2; box-shadow: none; }
.ops-stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 16px; }
.ops-stat { border-radius: 14px; background: #F3EDE1; padding: 14px 16px; }
.ops-stat span { display: block; font-size: 11px; color: var(--muted); }
.ops-stat b { display: block; margin-top: 5px; font-family: Georgia, serif; font-size: 25px; font-weight: 700; color: var(--ink); }
.ops-stat small { font-size: 11px; color: var(--muted); }
.table-wrap { overflow-x: auto; margin-top: 14px; border: 1px solid var(--line); border-radius: 12px; }
table { width: 100%; border-collapse: collapse; font-size: 12px; background: rgba(255,255,255,.25); }
th, td { padding: 9px 12px; text-align: left; border-bottom: 1px solid var(--line); }
th { background: rgba(15,31,28,.045); color: var(--ink-soft); font-size: 11px; letter-spacing: .04em; }
tr:last-child td { border-bottom: 0; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
.cell-bar { display: inline-block; height: 5px; border-radius: 3px; background: var(--orange); opacity: .65; min-width: 2px; }
details { margin-top: 14px; }
summary { cursor: pointer; font-size: 12px; color: var(--teal); font-weight: 700; }
.muted { color: var(--muted); }
.recs { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; }
.recs li { display: flex; gap: 14px; background: var(--card); border: 1px solid var(--line); border-radius: 15px; padding: 17px 18px; }
.rec-num { font-family: Georgia, serif; color: var(--orange); font-size: 20px; font-style: italic; line-height: 1.2; }
.recs h3 { margin: 0 0 5px; font-size: 14px; }
.recs p { margin: 0; font-size: 12.5px; color: var(--muted); line-height: 1.7; }
.method { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.method-card h3 { margin: 0 0 10px; font-size: 14px; }
.method-card p, .method-card li { color: var(--ink-soft); font-size: 12.5px; line-height: 1.8; }
.method-card ul { margin: 0; padding-left: 18px; }
.engine-badge { display: inline-flex; align-items: center; gap: 8px; margin-top: 10px; background: var(--teal-soft); color: #194A42; font-size: 11px; padding: 6px 10px; border-radius: 999px; }
.footer { display: flex; justify-content: space-between; gap: 20px; flex-wrap: wrap; margin-top: 44px; padding-top: 16px; border-top: 1px solid var(--line); color: var(--muted); font-size: 11px; letter-spacing: .03em; }
@media (max-width: 900px) {
  .hero { grid-template-columns: 1fr; padding: 34px 28px; }
  .hero-score { justify-content: flex-start; }
  .kpi-grid { grid-template-columns: repeat(2, 1fr); margin: -8px 14px 0; }
  .two-col, .method { grid-template-columns: 1fr; }
  .finding-grid, .recs { grid-template-columns: 1fr; }
}
@media (max-width: 560px) {
  .page { padding: 16px 12px 40px; }
  .masthead { align-items: flex-start; flex-direction: column; gap: 12px; }
  .masthead-meta { text-align: left; }
  .kpi-grid, .ops-stats { grid-template-columns: 1fr 1fr; }
  .analysis p { font-size: 13.5px; }
}
@media print {
  body { background: white; }
  .page { max-width: none; }
  .hero { background: #10201D !important; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .panel, .finding, .kpi { break-inside: avoid; box-shadow: none; }
}
"""


def render_html(profile: Dict[str, Any], narrative: Dict[str, Any]) -> str:
    meta = profile.get("meta", {})
    raw_q = profile["quality"]["raw"]
    clean_q = profile["quality"]["clean"]
    raw_score = float(raw_q.get("overall", 0))
    clean_score = float(clean_q.get("overall", 0))
    log = profile.get("cleaning", {})
    biz = profile.get("business", {})
    dataset = profile.get("dataset", {})
    engine_label, mode = _llm_label(profile)
    generated = _local_time(meta.get("generated_at", ""))
    rows_clean = int(clean_q.get("rows", 0))
    quarantined = int(log.get("quarantined", 0))
    rows_raw = int(raw_q.get("rows", 0))
    missing_total = int(raw_q.get("missing_cells", 0))
    dup_removed = int(log.get("exact_duplicates_removed", 0)) + int(
        log.get("conflicting_duplicate_rows_removed", 0)
    )
    findings = narrative.get("key_findings", [])
    analysis = narrative.get("analysis", [])
    recs = narrative.get("recommendations", [])
    analysis_html = "".join(f"<p>{esc(p)}</p>" for p in analysis)
    missing_chart = svg_missing_chart(
        raw_q.get("missing_by_column", {}), clean_q.get("missing_by_column", {})
    )
    rule_chart = svg_rule_chart(raw_q.get("rule_failures", {}))
    monthly_chart = svg_monthly_chart(biz.get("monthly", []))
    vendor_chart = svg_vendor_chart(biz.get("vendors", []))
    source_name = dataset.get("name", "shipments_raw.csv")
    dataset_note = dataset.get("note") or (
        "本报告使用可复现的合成运单数据，不包含真实客户、员工或实际业务明细。"
        if dataset.get("synthetic", True)
        else "本报告基于外部提供的数据生成；请按组织的数据分级要求保存与分享。"
    )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>运单数据质量与运营分析报告 · data-quality-copilot</title>
<style>{CSS}</style>
</head>
<body>
<div class="page">
  <header class="masthead">
    <div class="brand">
      <div class="brand-mark"></div>
      <div><div class="brand-name">DATA QUALITY <span>COPILOT</span></div>
      <span class="brand-sub">运单数据质量与运营分析 · 可复现的数据治理演示</span></div>
    </div>
    <div class="masthead-meta">报表生成 {esc(generated)}<br>输入文件 {esc(source_name)} · v{esc(meta.get('version', '0.1.0'))}</div>
  </header>

  <section class="hero">
    <div class="hero-copy">
      <p class="eyebrow">Quality engineering × Operations insight</p>
      <h1>先把数据<br>洗干净，<br>再谈洞察。</h1>
      <p class="hero-lead">{esc(narrative.get('executive_summary', ''))}</p>
      <div class="hero-tags"><span class="hero-tag">确定性清洗与隔离</span><span class="hero-tag">透明质量评分</span><span class="hero-tag">LLM 只解释聚合指标</span><span class="hero-tag">离线可复现</span></div>
    </div>
    <div class="hero-score" aria-label="质量分前后对比">
      <div class="score-pair">
        <div class="score-small">{svg_quality_ring(raw_score, "清洗前", "ringRaw", "#7B8E87")}</div>
        <div class="score-arrow">→</div>
        {svg_quality_ring(clean_score, "清洗后 · 分析就绪集", "ringClean")}
      </div>
      <div class="hero-note">加权口径：完整性 35% · 有效性 25% · 唯一性 20% · 一致性 20%</div>
    </div>
  </section>

  {gate_banner_html(profile)}

  <section class="kpi-grid" aria-label="关键数字">
    <div class="kpi"><span>原始运单</span><b>{rows_raw}</b><small>行 · {int(raw_q.get('columns', 14))} 个必填字段</small></div>
    <div class="kpi"><span>分析就绪集</span><b>{rows_clean}</b><small>行通过校验并去重</small></div>
    <div class="kpi"><span>人工复核队列</span><b>{quarantined}</b><small>行 · 带明确隔离原因</small></div>
    <div class="kpi"><span>必填空值 → 修复</span><b>{missing_total} → 0</b><small>去重移除 {dup_removed} 行</small></div>
  </section>

  <section class="section" id="judgement">
    <div class="section-head"><span class="num">01</span><h2>质量判断</h2><span class="note">基于本批次可计算、可审计的指标</span></div>
    <div class="analysis">{analysis_html}</div>
    <div class="finding-grid">{_finding_cards(findings)}</div>
  </section>

  <section class="section" id="quality">
    <div class="section-head"><span class="num">02</span><h2>质量工程</h2><span class="note">清洗前 vs 清洗后 · 只对分析就绪集计分</span></div>
    <div class="two-col">
      <div class="panel">
        <div class="panel-head"><h3>四项质量分</h3><span>raw / clean</span></div>
        {_bars(raw_q, clean_q)}
        <p class="muted" style="font-size:12px;margin:16px 0 0">唯一性 = 合格运单号数 / 行数；完整性按必填单元格计算，有效性按行检查解析与业务域，一致性检查日期顺序、状态与交付日期。具体定义见文末。</p>
      </div>
      <div class="stack">
        <div class="panel">{missing_chart}</div>
        <div class="panel">{rule_chart}</div>
      </div>
    </div>
    <div class="two-col" style="margin-top:16px">
      <div class="panel">
        <div class="panel-head"><h3>清洗动作</h3><span>cleaning log</span></div>
        <div class="table-wrap"><table>
          <thead><tr><th>动作</th><th class="num">计数</th></tr></thead>
          <tbody>
            <tr><td>完全重复行移除</td><td class="num">{int(log.get('exact_duplicates_removed', 0))}</td></tr>
            <tr><td>同运单号内容冲突组</td><td class="num">{int(log.get('conflicting_duplicate_groups', 0))}</td></tr>
            <tr><td>冲突组中移除的冗余行</td><td class="num">{int(log.get('conflicting_duplicate_rows_removed', 0))}</td></tr>
            <tr><td>进入隔离表</td><td class="num">{quarantined}</td></tr>
            <tr><td>运单号 / 订舱号规范化</td><td class="num">{int(log.get('field_fixes', {}).get('shipment_id_normalized', 0))} / {int(log.get('field_fixes', {}).get('booking_id_normalized', 0))}</td></tr>
            <tr><td>状态 / 国家 / 供应商规范化</td><td class="num">{int(log.get('field_fixes', {}).get('status_canonicalized', 0))} / {int(log.get('field_fixes', {}).get('origin_country_canonicalized', 0)) + int(log.get('field_fixes', {}).get('destination_country_canonicalized', 0))} / {int(log.get('field_fixes', {}).get('vendor_name_canonicalized', 0))}</td></tr>
          </tbody>
        </table></div>
      </div>
      <div class="panel">
        <div class="panel-head"><h3>必填字段缺失</h3><span>原始表 · 前 5 列</span></div>
        <div class="table-wrap"><table>
          <thead><tr><th>字段</th><th class="num">空值数</th><th>相对量</th></tr></thead>
          <tbody>{''.join(f"<tr><td>{esc(MISSING_COL_LABELS.get(k,k))}</td><td class='num'>{int(v)}</td><td><span class='cell-bar' style='width:{min(100, int(v) * 8)}%'></span></td></tr>" for k, v in sorted(raw_q.get('missing_by_column', {}).items(), key=lambda kv: -int(kv[1]))[:5])}</tbody>
        </table></div>
        <details><summary>展开全部规则命中</summary><div class="table-wrap"><table><thead><tr><th>规则</th><th class="num">行数</th></tr></thead><tbody>{_rules_table(raw_q.get('rule_failures', {}))}</tbody></table></div></details>
      </div>
    </div>
  </section>

  <section class="section" id="operations">
    <div class="section-head"><span class="num">03</span><h2>运营信号</h2><span class="note">分析就绪集 · 已交付运单</span></div>
    <div class="kpi-strip">
      <div class="kpi"><span>平均准时率</span><b>{pct(biz.get('on_time_rate'))}</b><small>{int(biz.get('on_time_shipments', 0))} / {int(biz.get('delivered_shipments', 0))} 票已交付</small></div>
      <div class="kpi"><span>已交付运单</span><b>{int(biz.get('delivered_shipments', 0))}</b><small>总运单 {int(biz.get('total_shipments', 0))} 行</small></div>
      <div class="kpi"><span>平均运输周期</span><b>{fnum(biz.get('avg_lead_time_days'), 1)}</b><small>天 · 发运至交付</small></div>
      <div class="kpi"><span>延误运单</span><b>{int(biz.get('late_shipments', 0))}</b><small>平均延误 {fnum(biz.get('late_avg_delay_days'), 1)} 天</small></div>
    </div>
    <div class="two-col">
      <div class="panel">{monthly_chart}</div>
      <div class="panel">{vendor_chart}</div>
    </div>
    <div class="two-col" style="margin-top:16px">
      <div class="panel">
        <div class="panel-head"><h3>月度明细</h3><span>已交付 / 准时率</span></div>
        <div class="table-wrap"><table>
          <thead><tr><th>月份</th><th class="num">已交付</th><th class="num">准时</th><th class="num">准时率</th><th class="num">运输周期</th></tr></thead>
          <tbody>{_monthly_table(biz.get('monthly', []))}</tbody>
        </table></div>
      </div>
      <div class="panel">
        <div class="panel-head"><h3>供应商明细</h3><span>至少 5 票已交付</span></div>
        <div class="table-wrap"><table>
          <thead><tr><th>供应商</th><th class="num">已交付</th><th class="num">准时率</th></tr></thead>
          <tbody>{_vendor_table(biz.get('vendors', []))}</tbody>
        </table></div>
        <p class="muted" style="font-size:12px;margin:12px 0 0">延迟原因（已交付且延迟）：{esc('；'.join(f"{r['reason']} {r['count']} 次" for r in (biz.get('delay_reasons') or [])[:5]) or '无')}</p>
      </div>
    </div>
  </section>

  <section class="section" id="actions">
    <div class="section-head"><span class="num">04</span><h2>行动清单</h2><span class="note">从数据质量到运营改进</span></div>
    <ol class="recs">{_recommendation_list(recs)}</ol>
  </section>

  <section class="section" id="method">
    <div class="section-head"><span class="num">05</span><h2>方法与边界</h2><span class="note">让每一个数字都能被复核</span></div>
    <div class="panel method">
      <div class="method-card">
        <h3>质量分口径</h3>
        <ul>
          <li><b>完整性 35%</b>：必填字段非空单元格 / 全部必填单元格。</li>
          <li><b>有效性 25%</b>：行内已填写的日期、金额、数量、状态、国家/供应商映射全部通过解析与业务域校验。</li>
          <li><b>唯一性 20%</b>：非空运单号去重数 / 行数。</li>
          <li><b>一致性 20%</b>：日期顺序、交付状态与交付日期匹配，并且显式 on_time_flag 不矛盾。</li>
        </ul>
        <p>质量分只用于同一流程内的前后对比，不等同于跨行业通用审计结论。</p>
      </div>
      <div class="method-card">
        <h3>清洗与叙述分工</h3>
        <ul>
          <li>清洗、去重、日期/数值解析、规则判断、聚合全部为确定性代码；结果可重跑。</li>
          <li>解释型叙述由 LLM 或离线模板生成；本报告使用：<b>{esc(engine_label)}</b>。</li>
          <li>若使用外部 LLM，仅发送本页中的聚合指标和列名，不发送逐行数据。</li>
        </ul>
        <div class="engine-badge"><span>叙述模式</span><span>{esc(mode)}</span></div>
        <p style="margin-top:12px">{esc(dataset_note)}</p>
      </div>
    </div>
  </section>

  <div class="footer">
    <span>data-quality-copilot · v{esc(meta.get('version', '0.1.0'))} · 可复现的分析工程演示</span>
    <span>生成的 HTML 无外部资源、无 JavaScript；图表为内联 SVG。</span>
  </div>
</div>
</body>
</html>"""


def render_markdown(profile: Dict[str, Any], narrative: Dict[str, Any]) -> str:
    meta = profile.get("meta", {})
    dataset = profile.get("dataset", {})
    dataset_note = dataset.get("note") or (
        "本报告使用可复现的合成运单数据，不包含真实客户、员工或实际业务明细。"
        if dataset.get("synthetic", True)
        else "本报告基于外部提供的数据生成；请按组织的数据分级要求保存与分享。"
    )
    raw_q = profile["quality"]["raw"]
    clean_q = profile["quality"]["clean"]
    log = profile.get("cleaning", {})
    biz = profile.get("business", {})
    engine_label, _ = _llm_label(profile)
    lines = [
        "# 运单数据质量与运营分析报告",
        "",
        f"- 输入文件：`{profile.get('dataset', {}).get('name', 'unknown')}`",
        f"- 数据来源：{dataset_note}",
        f"- 生成时间：{_local_time(meta.get('generated_at', ''))}",
        f"- 叙述引擎：{engine_label}",
        f"- 原始行数：{raw_q.get('rows', 0)}；分析就绪集：{clean_q.get('rows', 0)}；隔离：{log.get('quarantined', 0)}",
        "",
        *gate_markdown_lines(profile),
        "## 摘要",
        "",
        narrative.get("executive_summary", ""),
        "",
        "## 质量评分",
        "",
        "| 指标 | 清洗前 | 清洗后 | 权重 |",
        "|---|---:|---:|---:|",
    ]
    for key, label, weight in COMPONENTS:
        lines.append(
            f"| {label} | {raw_q.get(key, 0) * 100:.1f}% | {clean_q.get(key, 0) * 100:.1f}% | {weight} |"
        )
    lines += [
        f"| **综合** | **{raw_q.get('overall', 0):.1f}** | **{clean_q.get('overall', 0):.1f}** | 100% |",
        "",
        "## 数据清洗",
        "",
        f"- 完全重复行移除：{log.get('exact_duplicates_removed', 0)}",
        f"- 同运单号内容冲突组：{log.get('conflicting_duplicate_groups', 0)}（移除 {log.get('conflicting_duplicate_rows_removed', 0)} 行）",
        f"- 进入隔离表：{log.get('quarantined', 0)} 行",
        f"- 必填单元格空值：{raw_q.get('missing_cells', 0)} → {clean_q.get('missing_cells', 0)}",
        "",
        "## 关键发现",
        "",
    ]
    for item in narrative.get("key_findings", []):
        lines.append(
            f"- **{item.get('title', '')}**（{SEVERITY_LABELS.get(item.get('severity', 'info'), '观察')}）：{item.get('detail', '')}"
        )
    lines += ["", "## 分析", ""]
    for para in narrative.get("analysis", []):
        lines += [para, ""]
    lines += ["## 运营数据", ""]
    lines += [
        f"- 已交付运单：{biz.get('delivered_shipments', 0)}",
        f"- 平均准时率：{pct(biz.get('on_time_rate'))}",
        f"- 平均运输周期：{fnum(biz.get('avg_lead_time_days'), 1)} 天",
        f"- 延误运单：{biz.get('late_shipments', 0)}；平均延误：{fnum(biz.get('late_avg_delay_days'), 1)} 天",
        f"- 总成本（USD）：{fnum(biz.get('total_cost_usd'), 2)}；总重量（kg）：{fnum(biz.get('total_weight_kg'), 1)}",
        "",
        "### 月度数据",
        "",
        "| 月份 | 已交付 | 准时 | 准时率 | 平均运输周期(天) |",
        "|---|---:|---:|---:|---:|",
    ]
    for m in biz.get("monthly", []):
        lines.append(
            f"| {m.get('month', '')} | {m.get('delivered', 0)} | {m.get('on_time', 0)} | {pct(m.get('on_time_rate'))} | {fnum(m.get('avg_lead_time_days'), 1)} |"
        )
    lines += ["", "### 供应商（至少 5 票已交付）", "", "| 供应商 | 已交付 | 准时率 |", "|---|---:|---:|"]
    for v in biz.get("vendors", []):
        if int(v.get("delivered", 0)) >= 5:
            lines.append(f"| {v.get('vendor', '')} | {v.get('delivered', 0)} | {pct(v.get('on_time_rate'))} |")
    lines += ["", "## 建议", ""]
    for i, rec in enumerate(narrative.get("recommendations", []), 1):
        lines.append(f"{i}. **{rec.get('title', '')}**：{rec.get('detail', '')}")
    lines += [
        "",
        "## 方法与边界",
        "",
        "- 质量分是完整性 35% / 有效性 25% / 唯一性 20% / 一致性 20% 的透明加权，只用于同一流程内的前后对比。",
        "- 清洗、去重、规则判断与聚合均为确定性代码；叙述由离线模板或 LLM 生成，并仅接收聚合指标。",
        f"- **{dataset_note}**",
        "",
        "---",
        f"data-quality-copilot v{meta.get('version', '0.1.0')}",
    ]
    return "\n".join(lines)
