"""Small presentation helpers for contract gates shared by HTML/MD reports."""
from __future__ import annotations

from html import escape
from typing import Any, Dict, List, Mapping


def gate_banner_html(profile: Mapping[str, Any]) -> str:
    gates = profile.get("gates") or {}
    items = gates.get("items") or []
    if not items:
        return ""
    contract = profile.get("contract") or {}
    passed = bool(gates.get("passed"))
    accent = "#1F6B4F" if passed else "#A33C2F"
    tint = "#EEF7F1" if passed else "#FDF1EE"
    state = "PASS" if passed else "FAIL"
    rows = "".join(
        f'<div style="display:flex;gap:10px;align-items:baseline;padding:6px 0;border-top:1px solid {accent}22">'
        f'<span style="font-weight:700;color:{accent};min-width:42px">{escape("PASS" if item.get("passed") else "FAIL")}</span>'
        f'<span style="flex:1;color:#1d2a26">{escape(str(item.get("label", "")))}：{escape(str(item.get("actual_text", "")))}</span>'
        f'<span style="color:#60706a;font-size:12px">要求 {escape(str(item.get("requirement", "")))}</span>'
        f"</div>"
        for item in items
    )
    name = escape(str(contract.get("name", "contract")))
    version = escape(str(contract.get("version", "")))
    return (
        f'<section class="section" aria-label="验收契约">'
        f'<div style="border:1px solid {accent}55;background:{tint};border-radius:16px;padding:18px 22px;margin-top:0">'
        f'<div style="display:flex;justify-content:space-between;gap:16px;align-items:center;margin-bottom:8px">'
        f'<div><span style="letter-spacing:.12em;font-size:11px;color:#60706a">ACCEPTANCE CONTRACT</span>'
        f'<div style="font-family:Georgia,\'Noto Serif SC\',serif;font-size:20px;color:#14231f;margin-top:4px">验收契约 · {state}</div></div>'
        f'<span style="background:{accent};color:#fff;border-radius:999px;padding:5px 12px;font-size:12px">{escape(name)} v{version}</span>'
        f"</div>{rows}</div></section>"
    )


def gate_markdown_lines(profile: Mapping[str, Any]) -> List[str]:
    gates = profile.get("gates") or {}
    items = gates.get("items") or []
    if not items:
        return []
    contract = profile.get("contract") or {}
    passed = "通过" if gates.get("passed") else "未通过"
    lines = [
        f"> 验收契约：**{passed}** — {contract.get('name', 'contract')} v{contract.get('version', '')}",
        ">",
    ]
    for item in items:
        mark = "PASS" if item.get("passed") else "FAIL"
        lines.append(
            f"> - **{mark}** {item.get('label', '')}: {item.get('actual_text', '')}"
            f"（要求 {item.get('requirement', '')}）"
        )
    return lines + [""]
