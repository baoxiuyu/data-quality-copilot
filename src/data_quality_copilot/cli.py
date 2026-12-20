"""Command-line entry point: table -> audit/clean/report outputs."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pandas as pd

from .business import build_business_summary
from .cleaning import clean_shipments
from .contract import (
    add_cli_gate,
    default_contract,
    describe_contract,
    evaluate_gates,
    gate_summary,
    load_contract,
)
from .generic import clean_generic_frame, profile_generic
from .generic_reporting import render_generic_html, render_generic_markdown
from .graph import analyze_graph, load_graph_profile
from .graph_reporting import render_graph_html, render_graph_markdown
from .io_utils import read_table_flexible
from .llm import LLMError, llm_narrative, resolve_config
from .mapping import (
    apply_column_mapping,
    infer_column_mapping,
    load_column_mapping,
    should_use_partial,
)
from .network import analyze_network, load_network_profile
from .network_reporting import render_network_html, render_network_markdown
from .narrative import build_offline_narrative
from .partial import analyze_partial_shipments
from .partial_reporting import render_partial_html, render_partial_markdown
from .quality import assess_quality
from .reference import DATE_COLUMNS, RAW_COLUMNS, REQUIRED_COLUMNS, VERSION, extend_reference
from .reporting import render_html, render_markdown


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _prepare_csv(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for col in DATE_COLUMNS:
        if col in out.columns:
            out[col] = pd.to_datetime(out[col], errors="coerce").dt.strftime("%Y-%m-%d").fillna("")
    return out


def _mapping_info(
    source_columns: List[str],
    mapping: Dict[str, str],
    map_path: Path | None,
    mode: str,
) -> Dict[str, Any]:
    source_set = {str(col) for col in source_columns}
    mapped_sources = set(mapping)
    unmapped = [
        str(col)
        for col in source_columns
        if str(col) not in mapped_sources and str(col) not in RAW_COLUMNS and str(col) in source_set
    ]
    return {
        "mode": mode,
        "path": str(map_path) if map_path else None,
        "applied": {str(src): str(dst) for src, dst in mapping.items() if str(src) != str(dst)},
        "unmapped": unmapped,
    }


def _gate_block(
    args: argparse.Namespace,
    *,
    mode: str,
    quality_score: float | None = None,
    hygiene_score: float | None = None,
    rows_in: int | None = None,
    clean_rows: int | None = None,
    quarantined: int | None = None,
    network_score: float | None = None,
    network_errors: int | None = None,
) -> Dict[str, Any]:
    """Build the profile['gates'] block, including a CLI --fail-under item."""
    items = evaluate_gates(
        args.contract_data,
        mode=mode,
        quality_score=quality_score,
        hygiene_score=hygiene_score,
        rows_in=rows_in,
        clean_rows=clean_rows,
        quarantined=quarantined,
        network_score=network_score,
        network_errors=network_errors,
    )
    if args.fail_under is not None:
        if mode == "generic":
            cli_score = hygiene_score
        elif mode == "network":
            cli_score = network_score
        else:
            cli_score = quality_score
        items = add_cli_gate(items, float(args.fail_under), cli_score)
    return gate_summary(items)


def _print_gates(args: argparse.Namespace, gates: Dict[str, Any]) -> int:
    """Print gate results; return 0 on pass, 3 on any failed gate."""
    if not gates.get("items") and args.contract is None:
        return 0
    contract = args.contract_data
    state = "PASS" if gates.get("passed") else "FAIL"
    print(
        f"acceptance: {state} · {contract['name']} v{contract['version']} "
        f"(source={args.contract_source})"
    )
    for item in gates.get("items", []):
        mark = "PASS" if item["passed"] else "FAIL"
        print(
            f"  - [{mark}] {item['label']}: {item['actual_text']} "
            f"(要求 {item['requirement']})"
        )
    if gates.get("passed"):
        return 0
    failed = [
        f"{item['label']}={item['actual_text']}(要求 {item['requirement']})"
        for item in gates.get("items", [])
        if not item["passed"]
    ]
    print("ERROR: 验收契约未通过：" + "; ".join(failed), file=sys.stderr)
    return 3


def _make_profile(raw: pd.DataFrame, input_path: Path) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    missing_columns = [col for col in REQUIRED_COLUMNS if col not in raw.columns]
    if missing_columns:
        raise ValueError("输入 CSV 缺少必填列：" + ", ".join(missing_columns))
    # Keep non-required columns too; the cleaner will only use known fields.
    raw_quality = assess_quality(raw, "raw")
    result = clean_shipments(raw)
    clean_quality = assess_quality(result.clean, "clean")
    business = build_business_summary(result.clean)
    profile: Dict[str, Any] = {
        "meta": {
            "version": VERSION,
            "generated_at": _iso_now(),
            "mode": "shipment",
            "llm": {"engine": "offline-template", "mode": "offline", "model": None},
        },
        "dataset": {
            "name": input_path.name,
            "synthetic": input_path.name == "shipments_raw.csv",
            "path": str(input_path),
        },
        "quality": {"raw": raw_quality, "clean": clean_quality},
        "cleaning": result.log,
        "business": business,
    }
    return profile, result.clean, result.quarantine, result.log


def _choose_narrative(profile: Dict[str, Any], mode: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Return (narrative, llm-meta) for offline/auto/api modes."""
    cfg = resolve_config()
    if mode == "offline":
        return build_offline_narrative(profile), {
            "engine": "offline-template",
            "mode": "offline",
            "model": None,
        }
    if mode == "api":
        try:
            payload = llm_narrative(profile)
        except LLMError as exc:
            raise LLMError(f"LLM 模式失败：{exc}") from exc
        return payload, {
            "engine": "llm",
            "mode": "api",
            "model": cfg["model"],
        }
    # auto: use the LLM when a key exists; otherwise stay deterministic.
    if not cfg.get("api_key"):
        return build_offline_narrative(profile), {
            "engine": "offline-template",
            "mode": "auto",
            "model": None,
            "fallback_reason": "未配置 DQC_LLM_API_KEY / OPENAI_API_KEY",
        }
    try:
        payload = llm_narrative(profile)
    except LLMError as exc:
        return build_offline_narrative(profile), {
            "engine": "offline-template",
            "mode": "auto",
            "model": cfg["model"],
            "fallback_reason": str(exc)[:240],
        }
    return payload, {
        "engine": "llm",
        "mode": "auto",
        "model": cfg["model"],
    }


def _read_inputs(args: argparse.Namespace, input_path: Path) -> Tuple[pd.DataFrame, str, str, str]:
    raw, encoding_used, delimiter_used, sheet_used = read_table_flexible(
        input_path,
        encoding=args.encoding,
        delimiter=args.delimiter,
        no_header=args.no_header,
        sheet=args.sheet,
    )
    raw.columns = [str(col).strip() for col in raw.columns]
    return raw, encoding_used, delimiter_used, sheet_used


def _write_generic(
    raw: pd.DataFrame,
    input_path: Path,
    outdir: Path,
    args: argparse.Namespace,
    encoding_used: str,
    delimiter_used: str,
    sheet_used: str,
) -> int:
    profile = profile_generic(
        raw,
        input_path,
        encoding=encoding_used,
        delimiter=delimiter_used,
        note=args.dataset_note or None,
    )
    if sheet_used:
        profile.setdefault("dataset", {})["sheet"] = sheet_used
    cleaned, clean_log = clean_generic_frame(raw)
    summary = profile["summary"]
    gates = _gate_block(
        args,
        mode="generic",
        hygiene_score=summary.get("hygiene_score"),
        rows_in=summary.get("rows"),
        clean_rows=len(cleaned),
    )
    profile["contract"] = describe_contract(args.contract_data, args.contract_source)
    profile["gates"] = gates
    (outdir / "generic_profile.json").write_text(
        json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (outdir / "generic_cleaning_log.json").write_text(
        json.dumps(clean_log, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    cleaned.to_csv(outdir / "cleaned_generic.csv", index=False, encoding="utf-8-sig")
    (outdir / "report_zh.html").write_text(render_generic_html(profile), encoding="utf-8")
    (outdir / "report_zh.md").write_text(render_generic_markdown(profile), encoding="utf-8")
    counts = summary["issue_counts"]
    print("mode: generic")
    print(
        f"encoding={encoding_used or '未记录'} delimiter={delimiter_used!r}; "
        f"{summary['rows']} rows x {summary['columns']} columns; "
        f"missing={summary['missing_pct'] * 100:.1f}%; "
        f"duplicate_rows={summary['duplicate_rows']}; "
        f"hygiene_score={summary['hygiene_score']:.1f}"
    )
    print(
        f"issues: high={counts.get('high', 0)} medium={counts.get('medium', 0)} "
        f"low={counts.get('low', 0)} info={counts.get('info', 0)}"
    )
    print(f"reports: {outdir.resolve()}")
    for name in (
        "generic_profile.json",
        "generic_cleaning_log.json",
        "cleaned_generic.csv",
        "report_zh.html",
        "report_zh.md",
    ):
        print(f"  - {outdir / name}")
    return _print_gates(args, gates)


def _write_partial(
    mapped: pd.DataFrame,
    input_path: Path,
    outdir: Path,
    args: argparse.Namespace,
    mapping_info: Dict[str, Any],
    encoding_used: str,
    delimiter_used: str,
    sheet_used: str,
) -> int:
    partial_cfg = args.contract_data["partial"]
    result = analyze_partial_shipments(
        mapped,
        min_fields=partial_cfg["min_fields"],
        require_core_fields=partial_cfg["require_core_fields"],
    )
    meta = {
        "version": VERSION,
        "generated_at": _iso_now(),
        "mode": "partial",
        "llm": {"engine": "offline-template", "mode": "offline", "model": None},
    }
    dataset = {
        "name": input_path.name,
        "synthetic": False,
        "path": str(input_path),
        "encoding": encoding_used,
        "delimiter": delimiter_used,
        "note": args.dataset_note or "",
    }
    if sheet_used:
        dataset["sheet"] = sheet_used
    profile: Dict[str, Any] = {
        "meta": meta,
        "dataset": dataset,
        "available_fields": result.available_fields,
        "missing_fields": result.missing_fields,
        "quality": result.quality,
        "business": result.business,
        "cleaning": result.log,
        "mapping": mapping_info,
    }
    clean_quality = result.quality["clean"]
    gates = _gate_block(
        args,
        mode="partial",
        quality_score=clean_quality.get("overall"),
        rows_in=result.log.get("rows_in"),
        clean_rows=clean_quality.get("rows"),
        quarantined=result.log.get("quarantined"),
    )
    profile["contract"] = describe_contract(args.contract_data, args.contract_source)
    profile["gates"] = gates

    clean_out = _prepare_csv(result.clean)
    clean_out.to_csv(outdir / "cleaned_partial_shipments.csv", index=False, encoding="utf-8-sig")
    quarantine = result.quarantine.copy()
    if "quarantine_reasons" in quarantine.columns:
        quarantine["quarantine_reasons"] = quarantine["quarantine_reasons"].map(
            lambda value: "; ".join(value) if isinstance(value, (list, tuple)) else str(value)
        )
    quarantine = _prepare_csv(quarantine)
    quarantine.to_csv(outdir / "quarantine_partial_shipments.csv", index=False, encoding="utf-8-sig")
    (outdir / "partial_cleaning_log.json").write_text(
        json.dumps(result.log, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (outdir / "partial_quality_report.json").write_text(
        json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (outdir / "report_zh.html").write_text(render_partial_html(profile), encoding="utf-8")
    (outdir / "report_zh.md").write_text(render_partial_markdown(profile), encoding="utf-8")

    raw_q, clean_q = result.quality["raw"], result.quality["clean"]
    print("mode: partial")
    print(
        f"fields={len(result.available_fields)}/18 missing={len(result.missing_fields)}; "
        f"encoding={dataset.get('encoding') or '未记录'}; rows {result.log.get('rows_in', 0)} -> "
        f"{clean_q.get('rows', 0)}; quarantined={result.log.get('quarantined', 0)}; "
        f"quality {raw_q.get('overall', 0):.1f} -> {clean_q.get('overall', 0):.1f}"
    )
    print(f"reports: {outdir.resolve()}")
    for name in (
        "cleaned_partial_shipments.csv",
        "quarantine_partial_shipments.csv",
        "partial_cleaning_log.json",
        "partial_quality_report.json",
        "report_zh.html",
        "report_zh.md",
    ):
        print(f"  - {outdir / name}")
    return _print_gates(args, gates)


def _write_shipment(
    mapped: pd.DataFrame,
    input_path: Path,
    outdir: Path,
    args: argparse.Namespace,
    mapping_info: Dict[str, Any],
    encoding_used: str,
    delimiter_used: str,
    sheet_used: str,
) -> int:
    if args.reference:
        ref = json.loads(args.reference.read_text(encoding="utf-8"))
        extend_reference(
            countries=ref.get("countries", []),
            vendors=ref.get("vendors", {}),
        )
    profile, clean_df, quarantine_df, log = _make_profile(mapped, input_path)
    profile["dataset"]["encoding"] = encoding_used
    profile["dataset"]["delimiter"] = delimiter_used
    if args.dataset_note:
        profile["dataset"]["note"] = args.dataset_note
    if sheet_used:
        profile["dataset"]["sheet"] = sheet_used
    if mapping_info:
        profile["mapping"] = mapping_info
    clean_quality = profile["quality"]["clean"]
    gates = _gate_block(
        args,
        mode="shipment",
        quality_score=clean_quality.get("overall"),
        rows_in=profile["quality"]["raw"].get("rows"),
        clean_rows=clean_quality.get("rows"),
        quarantined=log.get("quarantined"),
    )
    profile["contract"] = describe_contract(args.contract_data, args.contract_source)
    profile["gates"] = gates
    narrative, llm_meta = _choose_narrative(profile, args.llm)
    profile["meta"]["llm"] = llm_meta

    clean_out = _prepare_csv(clean_df[RAW_COLUMNS + ["delay_days", "lead_time_days", "order_month"]])
    clean_out.to_csv(outdir / "cleaned_shipments.csv", index=False, encoding="utf-8-sig")

    quarantine = quarantine_df.copy()
    if "quarantine_reasons" in quarantine.columns:
        quarantine["quarantine_reasons"] = quarantine["quarantine_reasons"].map(
            lambda value: "; ".join(value) if isinstance(value, (list, tuple)) else str(value)
        )
    quarantine = _prepare_csv(quarantine)
    quarantine.to_csv(outdir / "quarantine_shipments.csv", index=False, encoding="utf-8-sig")

    (outdir / "cleaning_log.json").write_text(
        json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (outdir / "quality_report.json").write_text(
        json.dumps(
            {
                "meta": profile["meta"],
                "dataset": profile["dataset"],
                "quality": profile["quality"],
                "cleaning": profile["cleaning"],
                "business": profile["business"],
                "narrative": narrative,
                "mapping": profile.get("mapping"),
                "contract": profile.get("contract"),
                "gates": profile.get("gates"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (outdir / "report_zh.html").write_text(render_html(profile, narrative), encoding="utf-8")
    (outdir / "report_zh.md").write_text(render_markdown(profile, narrative), encoding="utf-8")

    raw_q, clean_q = profile["quality"]["raw"], profile["quality"]["clean"]
    print(
        f"done: {raw_q['rows']} raw rows -> {clean_q['rows']} analysis-ready rows; "
        f"quarantined={log.get('quarantined', 0)}; "
        f"quality {raw_q['overall']:.1f} -> {clean_q['overall']:.1f}"
    )
    print(f"narrative: {llm_meta.get('engine')} ({llm_meta.get('mode')})")
    print(f"reports: {outdir.resolve()}")
    for name in (
        "cleaned_shipments.csv",
        "quarantine_shipments.csv",
        "cleaning_log.json",
        "quality_report.json",
        "report_zh.html",
        "report_zh.md",
    ):
        print(f"  - {outdir / name}")
    return _print_gates(args, gates)


def _write_network(
    input_path: Path,
    outdir: Path,
    args: argparse.Namespace,
) -> int:
    layout = "london-multiplex"
    if args.network_profile:
        try:
            raw_profile = json.loads(args.network_profile.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise FileNotFoundError(f"找不到 network profile 文件：{args.network_profile}") from exc
        except json.JSONDecodeError as exc:
            raise ValueError(f"network profile JSON 无法解析：{exc}") from exc
        if not isinstance(raw_profile, dict):
            raise ValueError("network profile 顶层必须是 JSON 对象")
        layout = str(raw_profile.get("layout") or "london-multiplex")
    if layout == "table-graph":
        return _write_graph(input_path, outdir, args, load_graph_profile(args.network_profile))
    if layout != "london-multiplex":
        raise ValueError(
            f"不支持的 network profile layout={layout!r}；当前支持 table-graph 与 london-multiplex。"
        )
    return _write_london_network(input_path, outdir, args)


def _write_london_network(
    input_path: Path,
    outdir: Path,
    args: argparse.Namespace,
) -> int:
    network_profile = load_network_profile(args.network_profile)
    profile = analyze_network(
        input_path,
        profile=network_profile,
        note=args.dataset_note or "",
    )
    summary = profile["summary"]
    gates = _gate_block(
        args,
        mode="network",
        network_score=summary.get("quality_score"),
        network_errors=summary.get("issue_counts", {}).get("error", 0),
    )
    profile["contract"] = describe_contract(args.contract_data, args.contract_source)
    profile["gates"] = gates

    (outdir / "network_profile.json").write_text(
        json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    issue_columns = ["severity", "code", "file", "row", "entity", "message", "recommendation"]
    issues_df = pd.DataFrame(profile.get("issues", []))
    if issues_df.empty:
        issues_df = pd.DataFrame(columns=issue_columns)
    else:
        for column in issue_columns:
            if column not in issues_df.columns:
                issues_df[column] = ""
        issues_df = issues_df[issue_columns]
    issues_df.to_csv(outdir / "network_issues.csv", index=False, encoding="utf-8-sig")
    (outdir / "report_zh.html").write_text(render_network_html(profile), encoding="utf-8")
    (outdir / "report_zh.md").write_text(render_network_markdown(profile), encoding="utf-8")

    print("mode: network")
    print(
        f"network: nodes={summary.get('nodes', 0)} raw_edges={summary.get('raw_edges', 0)} "
        f"lines={summary.get('raw_lines', 0)} multiplex_edges={summary.get('multiplex_edges', 0)} "
        f"disruptions={summary.get('disruptions', 0)} disruption_files={summary.get('disruption_files', 0)} "
        f"disruption_edges={summary.get('disruption_edges', 0)}"
    )
    issue_counts = summary.get("issue_counts", {})
    print(
        f"quality={summary.get('quality_score', 0):.1f} "
        f"errors={issue_counts.get('error', 0)} warnings={issue_counts.get('warning', 0)} "
        f"checks: pass={summary.get('checks', {}).get('pass', 0)} warn={summary.get('checks', {}).get('warn', 0)} "
        f"fail={summary.get('checks', {}).get('fail', 0)}"
    )
    print(f"reports: {outdir.resolve()}")
    for name in (
        "network_profile.json",
        "network_issues.csv",
        "report_zh.html",
        "report_zh.md",
    ):
        print(f"  - {outdir / name}")
    return _print_gates(args, gates)


def _write_graph(
    input_path: Path,
    outdir: Path,
    args: argparse.Namespace,
    graph_profile: Dict[str, Any],
) -> int:
    profile = analyze_graph(input_path, graph_profile, note=args.dataset_note or "")
    summary = profile["summary"]
    gates = _gate_block(
        args,
        mode="network",
        network_score=summary.get("quality_score"),
        network_errors=summary.get("issue_counts", {}).get("error", 0),
    )
    profile["contract"] = describe_contract(args.contract_data, args.contract_source)
    profile["gates"] = gates

    (outdir / "graph_profile.json").write_text(
        json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    issue_columns = ["severity", "code", "file", "row", "entity", "message", "recommendation"]
    issues_df = pd.DataFrame(profile.get("issues", []))
    if issues_df.empty:
        issues_df = pd.DataFrame(columns=issue_columns)
    else:
        for column in issue_columns:
            if column not in issues_df.columns:
                issues_df[column] = ""
        issues_df = issues_df[issue_columns]
    issues_df.to_csv(outdir / "graph_issues.csv", index=False, encoding="utf-8-sig")
    (outdir / "report_zh.html").write_text(render_graph_html(profile), encoding="utf-8")
    (outdir / "report_zh.md").write_text(render_graph_markdown(profile), encoding="utf-8")

    print("mode: network (layout=table-graph)")
    print(
        f"graph: nodes={summary.get('nodes', 0)} edges={summary.get('edges', 0)} "
        f"tables={summary.get('edge_tables', 0)} self_loops={summary.get('self_loops', 0)} "
        f"duplicate_edges={summary.get('duplicate_edges', 0)} isolated_nodes={summary.get('isolated_nodes', 0)}"
    )
    issue_counts = summary.get("issue_counts", {})
    print(
        f"quality={summary.get('quality_score', 0):.1f} "
        f"errors={issue_counts.get('error', 0)} warnings={issue_counts.get('warning', 0)} "
        f"checks: pass={summary.get('checks', {}).get('pass', 0)} warn={summary.get('checks', {}).get('warn', 0)} "
        f"fail={summary.get('checks', {}).get('fail', 0)} skip={summary.get('checks', {}).get('skip', 0)}"
    )
    print(f"reports: {outdir.resolve()}")
    for name in (
        "graph_profile.json",
        "graph_issues.csv",
        "report_zh.html",
        "report_zh.md",
    ):
        print(f"  - {outdir / name}")
    return _print_gates(args, gates)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="data-quality-copilot",
        description=(
            "任意 CSV/Excel 的数据体检；完整运单走运单规则包，部分运单字段走 partial，"
            "数据集目录走 network 语义校验（London Multiplex 布局，或按 profile 驱动的通用图数据）。"
        ),
    )
    parser.add_argument(
        "-i", "--input", required=True, type=Path, help="输入文件（CSV/TSV/空白分隔文本/XLSX）或 network 数据集目录",
    )
    parser.add_argument(
        "-o", "--outdir", type=Path, default=Path("reports"), help="输出目录（默认 ./reports）",
    )
    parser.add_argument(
        "--llm",
        choices=("offline", "auto", "api"),
        default="auto",
        help="完整运单模式的叙述引擎：offline=离线模板，auto=有 Key 才调用 LLM，api=强制调用（partial/generic 不使用）",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "shipment", "partial", "generic", "network"),
        default=None,
        help=(
            "auto=14 必填字段齐全走运单规则包，否则有足够可识别字段走 partial，否则通用体检；"
            "shipment=强制完整运单；partial=强制部分运单字段；generic=强制通用体检；"
            "network=数据集目录语义校验（London 站点/线路/多重边/中断场景，或 table-graph 通用节点/边表；auto 遇目录自动选择）；"
            "省略时取契约 default_mode（内置 auto）"
        ),
    )
    parser.add_argument(
        "--column-map",
        type=Path,
        default=None,
        help=(
            "JSON 字段映射（源列名→标准字段名；平铺对象或 {\"mapping\": {...}}）。"
            "未提供时按内置中英文别名自动推断；仅用于 shipment/partial/auto"
        ),
    )
    parser.add_argument(
        "--encoding",
        choices=("auto", "utf-8-sig", "utf-8", "gb18030", "big5", "latin-1"),
        default="auto",
        help="文本编码；默认自动尝试 utf-8-sig/utf-8/gb18030 等（xlsx 不使用）",
    )
    parser.add_argument(
        "--delimiter",
        choices=("auto", ",", ";", "tab", "|", "whitespace", "space"),
        default="auto",
        help="文本分隔符；whitespace/space 表示按连续空白切分（xlsx 不使用）",
    )
    parser.add_argument(
        "--no-header",
        action="store_true",
        help="输入没有表头；列名将变为 col_1...col_n",
    )
    parser.add_argument(
        "--sheet",
        default=None,
        help="Excel 工作表名或 0 起的序号（仅 .xlsx/.xlsm；默认第一张表）",
    )
    parser.add_argument(
        "--reference",
        type=Path,
        default=None,
        help="参考数据扩展 JSON（键：countries 列表、vendors 的 id→名称映射）",
    )
    parser.add_argument(
        "--network-profile",
        type=Path,
        default=None,
        help=(
            "network profile JSON；layout=table-graph 走通用图校验（节点/边表列映射、方向、要素开关与期望数量），"
            "layout=london-multiplex 或省略走 London 专用 profile；network 模式下省略时使用 London 默认"
        ),
    )
    parser.add_argument(
        "--dataset-note",
        default="",
        help="写入报告的数据来源说明（真实/合成、子集范围、字段适配说明等）",
    )
    parser.add_argument(
        "--contract",
        type=Path,
        default=None,
        help="验收契约 JSON（default_mode、partial 阈值、质量/隔离率/行数/卫生分门槛）；省略则用内置默认（不启用验收门）",
    )
    parser.add_argument(
        "--fail-under",
        type=float,
        default=None,
        help="质量分阈值（0-100）；低于阈值时仍写出报告，但以退出码 3 结束",
    )
    args = parser.parse_args(argv)

    input_path: Path = args.input
    if not input_path.exists():
        parser.error(f"找不到输入文件：{input_path}")
    is_directory = input_path.is_dir()
    if args.sheet and (is_directory or input_path.suffix.lower() not in (".xlsx", ".xlsm")):
        parser.error("--sheet 仅适用于 .xlsx/.xlsm 输入")
    if args.fail_under is not None and not 0 <= args.fail_under <= 100:
        parser.error("--fail-under 必须在 0 到 100 之间")
    try:
        if args.contract:
            args.contract_data = load_contract(args.contract)
            args.contract_source = str(args.contract)
        else:
            args.contract_data = default_contract()
            args.contract_source = "builtin"
        args.mode = args.mode or args.contract_data["default_mode"]
        if is_directory:
            if args.mode == "auto":
                args.mode = "network"
            elif args.mode != "network":
                parser.error("输入是数据集目录，只能用 --mode network/auto")
        elif args.mode == "network":
            parser.error("network 模式需要数据集目录（-i 指向目录）")
        if args.mode == "network":
            if args.column_map:
                parser.error("--column-map 不能与 network 模式同用")
            if args.sheet or args.no_header:
                parser.error("network 模式不接受 --sheet / --no-header（network 文件格式自动识别）")
            if args.encoding != "auto" or args.delimiter != "auto":
                parser.error("network 模式不接受 --encoding / --delimiter（network 文件格式自动识别）")
            if args.reference:
                parser.error("--reference 仅用于运单模式，不能与 network 模式同用")
        else:
            if args.network_profile:
                parser.error("--network-profile 仅用于 network 模式")
        if args.mode == "generic" and args.column_map:
            parser.error("--column-map 不能与 generic 模式同用（--mode generic 或契约 default_mode=generic）")
    except (ValueError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    outdir: Path = args.outdir
    outdir.mkdir(parents=True, exist_ok=True)

    try:
        if args.mode == "network":
            return _write_network(input_path, outdir, args)
        raw, encoding_used, delimiter_used, sheet_used = _read_inputs(args, input_path)

        mapping: Dict[str, str] | None = None
        mapped = raw
        mapping_mode = "auto"
        if args.column_map:
            mapping = load_column_mapping(args.column_map)
            mapping_mode = "file"
            mapped = apply_column_mapping(raw, mapping)
        elif args.mode != "generic":
            mapping = infer_column_mapping(raw.columns)
            mapped = apply_column_mapping(raw, mapping) if mapping else raw.copy()

        mapped_present = [col for col in RAW_COLUMNS if col in mapped.columns]
        missing_required = [col for col in REQUIRED_COLUMNS if col not in mapped.columns]
        partial_cfg = args.contract_data["partial"]
        if args.mode == "auto":
            if not missing_required:
                mode = "shipment"
            elif should_use_partial(
                mapped_present,
                min_fields=partial_cfg["min_fields"],
                require_core_fields=partial_cfg["require_core_fields"],
            ):
                mode = "partial"
            else:
                mode = "generic"
        elif args.mode == "shipment":
            if missing_required:
                raise ValueError("运单模式缺少必填列：" + ", ".join(missing_required))
            mode = "shipment"
        elif args.mode == "partial":
            if not should_use_partial(
                mapped_present,
                min_fields=partial_cfg["min_fields"],
                require_core_fields=partial_cfg["require_core_fields"],
            ):
                raise ValueError(
                    f"部分运单模式至少需要 {partial_cfg['min_fields']} 个可识别字段"
                    + ("且包含核心字段" if partial_cfg["require_core_fields"] else "")
                    + "；"
                    f"当前识别到 {len(mapped_present)} 个：{', '.join(mapped_present) or '无'}"
                )
            mode = "partial"
        else:
            mode = "generic"

        if mode == "generic":
            return _write_generic(
                raw, input_path, outdir, args, encoding_used, delimiter_used, sheet_used
            )

        if args.reference:
            ref = json.loads(args.reference.read_text(encoding="utf-8"))
            extend_reference(
                countries=ref.get("countries", []),
                vendors=ref.get("vendors", {}),
            )

        mapping_info = _mapping_info(raw.columns, mapping or {}, args.column_map, mapping_mode)
        if mode == "shipment":
            return _write_shipment(
                mapped, input_path, outdir, args, mapping_info,
                encoding_used, delimiter_used, sheet_used,
            )
        return _write_partial(
            mapped, input_path, outdir, args, mapping_info,
            encoding_used, delimiter_used, sheet_used,
        )
    except (ValueError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except LLMError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
