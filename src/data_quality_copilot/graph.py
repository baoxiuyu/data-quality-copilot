"""Schema-driven graph dataset validation.

Unlike the London ``network`` layout, this engine makes no assumption about
what the nodes mean.  A small JSON profile declares where the node and edge
tables are, which columns are IDs / endpoints / optional attributes, and
whether the graph is directed or may contain self-loops.  Everything else is
generic graph quality: unique IDs, endpoint references, duplicate edges,
weights, layers, isolated nodes and expected counts.

The checks are deterministic and read-only.  The profile is validated strictly
so a typo cannot silently disable a check.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence

import pandas as pd

from .io_utils import read_table_flexible
from .reference import VERSION

GRAPH_LAYOUT = "table-graph"
_TOP_KEYS = {
    "layout", "name", "version", "description", "source",
    "directed", "allow_self_loops", "nodes", "edges", "expectations",
}
_TOP_REQUIRED = {
    "layout", "name", "version", "description", "directed",
    "allow_self_loops", "edges",
}
_NODE_KEYS = {
    "path", "delimiter", "encoding", "no_header", "columns", "id_column",
    "label_column", "latitude_column", "longitude_column", "latitude_range",
    "longitude_range", "sheet",
}
_EDGE_KEYS = {
    "name", "path", "delimiter", "encoding", "no_header", "columns",
    "source_column", "target_column", "weight_column", "layer_column",
    "allowed_layers", "allow_self_loops", "sheet",
}
_EXPECTATION_KEYS = {"node_count", "edge_count", "edge_counts"}
_DELIMITERS = {"auto", "whitespace", "space", ",", ";", "\t", "|", "tab"}
_ENCODINGS = {"auto", "utf-8-sig", "utf-8", "gb18030", "big5", "latin-1"}

CHECK_DEFS: List[tuple[str, str]] = [
    ("files", "文件读取与 schema"),
    ("node_ids", "节点 ID 唯一性与完整性"),
    ("node_coordinates", "节点坐标（如配置）"),
    ("endpoints", "边端点非空与引用完整"),
    ("duplicates", "重复边"),
    ("self_loops", "自环"),
    ("weights", "权重（如配置）"),
    ("layers", "关系层（如配置）"),
    ("counts", "profile 期望数量"),
    ("coverage", "孤立节点"),
]


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _require_object_keys(obj: Mapping[str, Any], allowed: set[str], required: set[str], context: str) -> None:
    if not isinstance(obj, Mapping):
        raise ValueError(f"{context} 必须是 JSON 对象")
    extra = set(obj) - allowed
    if extra:
        raise ValueError(f"{context} 包含未知字段：" + ", ".join(sorted(map(str, extra))))
    missing = required - set(obj)
    if missing:
        raise ValueError(f"{context} 缺少字段：" + ", ".join(sorted(map(str, missing))))


def _validate_range(value: Any, name: str) -> None:
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"{name} 必须是 [min, max] 两元素数组")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value):
        raise ValueError(f"{name} 的两个元素必须是数字")
    if value[0] > value[1]:
        raise ValueError(f"{name} 的 min 不能大于 max")


def _validate_common_file(cfg: Mapping[str, Any], context: str) -> None:
    if not _is_text(cfg.get("path")):
        raise ValueError(f"{context}.path 必须是非空字符串")
    if not isinstance(cfg.get("delimiter"), str) or cfg["delimiter"].lower() not in _DELIMITERS:
        raise ValueError(f"{context}.delimiter 必须是 {sorted(_DELIMITERS)} 之一")
    if "encoding" in cfg and (not isinstance(cfg["encoding"], str) or cfg["encoding"].lower() not in _ENCODINGS):
        raise ValueError(f"{context}.encoding 必须是 {sorted(_ENCODINGS)} 之一")
    if not isinstance(cfg.get("no_header"), bool):
        raise ValueError(f"{context}.no_header 必须是 true/false")
    if "columns" in cfg:
        cols = cfg["columns"]
        if not isinstance(cols, list) or not all(_is_text(item) for item in cols) or not cols:
            raise ValueError(f"{context}.columns 必须是非空字符串数组")
        if len(set(cols)) != len(cols):
            raise ValueError(f"{context}.columns 不能有重复列名")
    if cfg.get("no_header") and not cfg.get("columns"):
        raise ValueError(f"{context} 在 no_header=true 时必须提供 columns（列顺序）")
    if "sheet" in cfg and cfg["sheet"] is not None and not isinstance(cfg["sheet"], (str, int)):
        raise ValueError(f"{context}.sheet 必须是工作表名、0 起序号或 null")


def validate_graph_profile(profile: Mapping[str, Any]) -> Dict[str, Any]:
    _require_object_keys(profile, _TOP_KEYS, _TOP_REQUIRED, "graph profile")
    if profile.get("layout") != GRAPH_LAYOUT:
        raise ValueError("graph profile 的 layout 必须是 table-graph")
    for key in ("name", "version", "description"):
        if not _is_text(profile.get(key)):
            raise ValueError(f"graph profile.{key} 必须是非空字符串")
    if "source" in profile and profile["source"] is not None and not isinstance(profile["source"], str):
        raise ValueError("graph profile.source 必须是字符串")
    if not isinstance(profile.get("directed"), bool):
        raise ValueError("graph profile.directed 必须是 true/false")
    if not isinstance(profile.get("allow_self_loops"), bool):
        raise ValueError("graph profile.allow_self_loops 必须是 true/false")

    nodes = profile.get("nodes")
    if nodes is not None:
        _require_object_keys(nodes, _NODE_KEYS, {"path", "delimiter", "no_header", "id_column"}, "graph profile.nodes")
        _validate_common_file(nodes, "graph profile.nodes")
        for key in ("id_column", "label_column", "latitude_column", "longitude_column"):
            if key in nodes and nodes[key] is not None and not _is_text(nodes[key]):
                raise ValueError(f"graph profile.nodes.{key} 必须是非空字符串或 null")
        has_lat = bool(nodes.get("latitude_column"))
        has_lon = bool(nodes.get("longitude_column"))
        if has_lat != has_lon:
            raise ValueError("graph profile.nodes.latitude_column 与 longitude_column 必须同时配置")
        for key in ("latitude_range", "longitude_range"):
            if key in nodes and nodes[key] is not None:
                _validate_range(nodes[key], f"graph profile.nodes.{key}")

    edges = profile.get("edges")
    if not isinstance(edges, list) or not edges:
        raise ValueError("graph profile.edges 必须是非空数组")
    names: set[str] = set()
    for index, edge in enumerate(edges):
        context = f"graph profile.edges[{index}]"
        _require_object_keys(edge, _EDGE_KEYS, {"name", "path", "delimiter", "no_header", "source_column", "target_column"}, context)
        _validate_common_file(edge, context)
        if not _is_text(edge.get("name")):
            raise ValueError(f"{context}.name 必须是非空字符串")
        if edge["name"] in names:
            raise ValueError(f"edge 表名重复：{edge['name']}")
        names.add(edge["name"])
        for key in ("source_column", "target_column"):
            if not _is_text(edge.get(key)):
                raise ValueError(f"{context}.{key} 必须是非空字符串")
        for key in ("weight_column", "layer_column"):
            if key in edge and edge[key] is not None and not _is_text(edge[key]):
                raise ValueError(f"{context}.{key} 必须是非空字符串或 null")
        if edge.get("layer_column") is None and edge.get("allowed_layers") is not None:
            raise ValueError(f"{context}.allowed_layers 只能在配置 layer_column 时使用")
        if "allowed_layers" in edge and edge["allowed_layers"] is not None:
            layers = edge["allowed_layers"]
            if not isinstance(layers, list) or not layers or not all(isinstance(x, (str, int)) and not isinstance(x, bool) for x in layers):
                raise ValueError(f"{context}.allowed_layers 必须是非空字符串/整数数组")
        if "allow_self_loops" in edge and not isinstance(edge["allow_self_loops"], bool):
            raise ValueError(f"{context}.allow_self_loops 必须是 true/false")

    expectations = profile.get("expectations", {})
    if expectations is None:
        expectations = {}
    _require_object_keys(expectations, _EXPECTATION_KEYS, set(), "graph profile.expectations")
    for key in ("node_count", "edge_count"):
        if key in expectations:
            value = expectations[key]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"graph profile.expectations.{key} 必须是非负整数")
    if "edge_counts" in expectations:
        counts = expectations["edge_counts"]
        if not isinstance(counts, Mapping):
            raise ValueError("graph profile.expectations.edge_counts 必须是对象")
        unknown = set(map(str, counts)) - names
        if unknown:
            raise ValueError("expectations.edge_counts 含未知表名：" + ", ".join(sorted(unknown)))
        for key, value in counts.items():
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"expectations.edge_counts.{key} 必须是非负整数")

    result = copy.deepcopy(dict(profile))
    result["expectations"] = copy.deepcopy(dict(expectations))
    return result


def load_graph_profile(path: str | Path) -> Dict[str, Any]:
    profile_path = Path(path)
    if not profile_path.exists():
        raise FileNotFoundError(f"找不到通用图 profile 文件：{profile_path}")
    try:
        payload = json.loads(profile_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"通用图 profile JSON 无法解析：{exc}") from exc
    if not isinstance(payload, Mapping):
        raise ValueError("通用图 profile 顶层必须是 JSON 对象")
    return validate_graph_profile(payload)


def _issue(
    issues: List[Dict[str, Any]],
    severity: str,
    code: str,
    message: str,
    *,
    file: str = "",
    row: int | None = None,
    entity: str = "",
    recommendation: str = "",
) -> None:
    issues.append(
        {
            "severity": severity,
            "code": code,
            "message": message,
            "file": file,
            "row": row,
            "entity": entity,
            "recommendation": recommendation,
        }
    )


def _examples(values: Iterable[Any], limit: int = 5) -> str:
    items = [str(value) for value in values]
    shown = ", ".join(items[:limit])
    if len(items) > limit:
        shown += f" …（共 {len(items)} 个）"
    return shown


def _read_table(root: Path, cfg: Mapping[str, Any], kind: str, issues: List[Dict[str, Any]]) -> pd.DataFrame | None:
    path = root / cfg["path"]
    try:
        frame, _encoding, _delimiter, _sheet = read_table_flexible(
            path,
            encoding=str(cfg.get("encoding", "auto")),
            delimiter=str(cfg.get("delimiter", "auto")),
            no_header=bool(cfg.get("no_header", False)),
            sheet=cfg.get("sheet"),
        )
    except Exception as exc:  # noqa: BLE001 - report parse errors instead of crashing the audit
        _issue(
            issues,
            "error",
            "FILE_READ_ERROR",
            f"{kind}文件读取失败：{exc}",
            file=str(cfg["path"]),
            recommendation="检查 path、delimiter、encoding、no_header、sheet 与文件内容是否匹配。",
        )
        return None
    frame = frame.fillna("").astype(str).apply(lambda col: col.str.strip())
    configured_columns = cfg.get("columns")
    if configured_columns:
        if len(configured_columns) != len(frame.columns):
            _issue(
                issues,
                "error",
                "COLUMN_COUNT_MISMATCH",
                f"{kind}配置了 {len(configured_columns)} 个列名，但文件实际有 {len(frame.columns)} 列。",
                file=str(cfg["path"]),
                recommendation="让 profile.columns 与文件实际列数、列顺序一致。",
            )
        else:
            frame.columns = [str(col) for col in configured_columns]
    return frame


def _check_columns(frame: pd.DataFrame, columns: Sequence[str], code: str, kind: str, file_name: str, issues: List[Dict[str, Any]]) -> List[str]:
    present = [str(col) for col in frame.columns]
    missing = [col for col in columns if col not in present]
    for col in missing:
        _issue(
            issues,
            "error",
            code,
            f"{kind}缺少配置列 {col!r}；现有列：{_examples(present, 8)}",
            file=file_name,
            recommendation="检查 profile 的列名/columns 与表头或文件列顺序；必要时在 profile 中显式声明 columns。",
        )
    return [col for col in columns if col in present]


def _node_positions_line(no_header: bool, index: int) -> int:
    return index + 1 if no_header else index + 2


def _check_node_coordinates(
    nodes: pd.DataFrame,
    cfg: Mapping[str, Any],
    issues: List[Dict[str, Any]],
) -> Dict[str, Any]:
    result = {"checked": True, "lat_range": None, "lon_range": None, "invalid": 0, "out_of_range": 0}
    lat_col = str(cfg["latitude_column"])
    lon_col = str(cfg["longitude_column"])
    _check_columns(nodes, [lat_col, lon_col], "NODE_COORD_COLUMN_MISSING", "节点表", cfg["path"], issues)
    if lat_col not in nodes.columns or lon_col not in nodes.columns:
        result["checked"] = False
        return result
    lat = pd.to_numeric(nodes[lat_col], errors="coerce")
    lon = pd.to_numeric(nodes[lon_col], errors="coerce")
    invalid_mask = lat.isna() | lon.isna()
    result["invalid"] = int(invalid_mask.sum())
    if result["invalid"]:
        bad_rows = [str(row) for row in nodes.index[invalid_mask][:8]]
        _issue(
            issues,
            "error",
            "NODE_COORD_INVALID",
            f"节点坐标有 {result['invalid']} 行无法解析为数值（行：{_examples(bad_rows)}）。",
            file=cfg["path"],
            recommendation="修正坐标字段，或不要把非坐标字段配置为 latitude_column / longitude_column。",
        )
    for key, series, label in ((("lat_range", "latitude_range"), lat, "纬度"), (("lon_range", "longitude_range"), lon, "经度")):
        actual_key, cfg_key = key
        bounds = cfg.get(cfg_key)
        if bounds is None:
            continue
        lo, hi = float(bounds[0]), float(bounds[1])
        mask = series.notna() & ((series < lo) | (series > hi))
        count = int(mask.sum())
        result["out_of_range"] += count
        result[actual_key] = [float(series.min()) if series.notna().any() else None, float(series.max()) if series.notna().any() else None]
        if count:
            bad = [str(value) for value in series[mask].head(8)]
            _issue(
                issues,
                "error",
                "NODE_COORD_OUT_OF_RANGE",
                f"{label}有 {count} 行超出 profile 范围 [{lo}, {hi}]（示例：{_examples(bad)}）。",
                file=cfg["path"],
                recommendation="确认单位/坐标系是否一致；如果 profile 范围是错的，以数据文档为准修改范围。",
            )
    return result


def _effective_allow_self_loops(profile: Mapping[str, Any], edge: Mapping[str, Any]) -> bool:
    return bool(edge.get("allow_self_loops", profile["allow_self_loops"]))


def _check_status(issues: Sequence[Mapping[str, Any]], codes: set[str]) -> tuple[str, str]:
    relevant = [item for item in issues if item.get("code") in codes]
    if any(item.get("severity") == "error" for item in relevant):
        return "fail", "；".join(str(item.get("message", "")) for item in relevant[:2])[:240]
    if any(item.get("severity") == "warning" for item in relevant):
        return "warn", "；".join(str(item.get("message", "")) for item in relevant[:2])[:240]
    return "pass", ""


def analyze_graph(
    root: str | Path,
    profile: Mapping[str, Any],
    *,
    note: str = "",
) -> Dict[str, Any]:
    """Read graph files and run the generic graph checks.

    ``profile`` should already have been validated by validate_graph_profile.
    File-level errors are reported as issues instead of aborting, so an audit
    of a broken dataset still produces a useful report.
    """
    spec = validate_graph_profile(profile)
    dataset_root = Path(root)
    if not dataset_root.is_dir():
        raise FileNotFoundError(f"输入必须是网络数据目录：{dataset_root}")
    issues: List[Dict[str, Any]] = []
    file_hashes: Dict[str, str] = {}
    files_read: List[Dict[str, Any]] = []

    # ---- nodes ----
    node_cfg = spec.get("nodes")
    node_present = node_cfg is not None
    node_ids: set[str] | None = None
    node_stats: Dict[str, Any] = {
        "present": node_present,
        "source": "file" if node_present else "derived_from_edges",
        "count": 0,
        "unique_ids": 0,
        "duplicate_ids": 0,
        "empty_ids": 0,
        "unique_labels": 0,
        "coordinates": None,
    }
    nodes_for_coverage: set[str] = set()
    if node_present:
        node_frame = _read_table(dataset_root, node_cfg, "节点表", issues)
        node_file = str(node_cfg["path"])
        if node_frame is not None:
            file_hashes[node_file] = _sha256(dataset_root / node_cfg["path"])
            files_read.append({"kind": "nodes", "path": node_file, "role": "节点表"})
            node_stats["count"] = int(len(node_frame))
            id_col = str(node_cfg["id_column"])
            id_present = _check_columns(node_frame, [id_col], "NODE_COLUMN_MISSING", "节点表", node_file, issues)
            if id_present:
                ids = node_frame[id_col].astype(str).str.strip()
                node_stats["empty_ids"] = int((ids == "").sum())
                if node_stats["empty_ids"]:
                    bad_rows = [str(i + (1 if node_cfg.get("no_header") else 2)) for i in node_frame.index[ids == ""][:8]]
                    _issue(
                        issues,
                        "error",
                        "NODE_ID_EMPTY",
                        f"节点表有 {node_stats['empty_ids']} 行 ID 为空（行：{_examples(bad_rows)}）。",
                        file=node_file,
                        recommendation="补全节点 ID 或删除空行；节点主键不能为空。",
                    )
                non_empty = ids[ids != ""]
                duplicate_mask = non_empty.duplicated(keep=False)
                node_stats["duplicate_ids"] = int(duplicate_mask.sum())
                node_stats["unique_ids"] = int(non_empty.nunique())
                node_ids = set(non_empty.tolist())
                nodes_for_coverage = set(node_ids)
                if node_stats["duplicate_ids"]:
                    dup_values = sorted(set(non_empty[duplicate_mask].tolist()))
                    _issue(
                        issues,
                        "error",
                        "NODE_ID_DUPLICATE",
                        f"节点 ID 有 {len(dup_values)} 个值重复（共 {node_stats['duplicate_ids']} 行）：{_examples(dup_values)}。",
                        file=node_file,
                        recommendation="先消歧节点 ID，再建边；不要用显示名称代替主键。",
                    )
                label_col = node_cfg.get("label_column")
                if label_col:
                    if label_col not in node_frame.columns:
                        _issue(
                            issues,
                            "error",
                            "NODE_COLUMN_MISSING",
                            f"节点表缺少配置的 label_column {label_col!r}。",
                            file=node_file,
                            recommendation="修正 profile.nodes.label_column 或文件列名。",
                        )
                    else:
                        labels = node_frame[label_col].astype(str).str.strip()
                        node_stats["unique_labels"] = int(labels[labels != ""].nunique())
            if node_cfg.get("latitude_column") and node_cfg.get("longitude_column"):
                node_stats["coordinates"] = _check_node_coordinates(node_frame, node_cfg, issues)
            else:
                node_stats["coordinates"] = None

    # ---- edges ----
    edge_stats: List[Dict[str, Any]] = []
    total_edges = 0
    total_self_loops = 0
    total_duplicates = 0
    used_nodes: set[str] = set()
    endpoint_reference_possible = node_ids is not None
    edge_frames: List[tuple[Mapping[str, Any], pd.DataFrame]] = []
    for edge_cfg in spec["edges"]:
        edge_file = str(edge_cfg["path"])
        edge_frame = _read_table(dataset_root, edge_cfg, f"边表 {edge_cfg['name']}", issues)
        stats: Dict[str, Any] = {
            "name": edge_cfg["name"],
            "path": edge_file,
            "rows": 0,
            "duplicates": 0,
            "self_loops": 0,
            "empty_endpoints": 0,
            "unknown_endpoints": 0,
            "weights": None,
            "layers": None,
        }
        edge_stats.append(stats)
        if edge_frame is None:
            continue
        file_hashes[edge_file] = _sha256(dataset_root / edge_cfg["path"])
        files_read.append({"kind": "edges", "name": edge_cfg["name"], "path": edge_file, "role": f"边表：{edge_cfg['name']}"})
        stats["rows"] = int(len(edge_frame))
        total_edges += int(len(edge_frame))
        edge_frames.append((edge_cfg, edge_frame))
        source_col = str(edge_cfg["source_column"])
        target_col = str(edge_cfg["target_column"])
        present = _check_columns(edge_frame, [source_col, target_col], "EDGE_COLUMN_MISSING", f"边表 {edge_cfg['name']}", edge_file, issues)
        if len(present) < 2:
            continue
        src = edge_frame[source_col].astype(str).str.strip()
        dst = edge_frame[target_col].astype(str).str.strip()
        empties = (src == "") | (dst == "")
        stats["empty_endpoints"] = int(empties.sum())
        if stats["empty_endpoints"]:
            bad_rows = [str(i + (1 if edge_cfg.get("no_header") else 2)) for i in edge_frame.index[empties][:8]]
            _issue(
                issues,
                "error",
                "EDGE_ENDPOINT_EMPTY",
                f"边表 {edge_cfg['name']} 有 {stats['empty_endpoints']} 行端点为空（行：{_examples(bad_rows)}）。",
                file=edge_file,
                recommendation="删除空行/补全端点；边的 source 与 target 不能为空。",
            )
        valid = ~empties
        used_nodes.update(src[valid].tolist())
        used_nodes.update(dst[valid].tolist())
        if endpoint_reference_possible and node_ids is not None:
            unknown_mask = valid & (~src.isin(node_ids) | ~dst.isin(node_ids))
            stats["unknown_endpoints"] = int(unknown_mask.sum())
            if stats["unknown_endpoints"]:
                examples = [f"{s} -> {t}" for s, t in zip(src[unknown_mask].head(8), dst[unknown_mask].head(8))]
                _issue(
                    issues,
                    "error",
                    "EDGE_UNKNOWN_NODE",
                    f"边表 {edge_cfg['name']} 有 {stats['unknown_endpoints']} 行引用了节点表中不存在的节点：{_examples(examples, 4)}。",
                    file=edge_file,
                    recommendation="补齐节点清单或修正节点 ID；在对照通过前不要计算度、路径或中心性。",
                )
        dup_cols = [source_col, target_col]
        if spec["directed"]:
            dup_mask = edge_frame.duplicated(subset=dup_cols, keep="first")
            order_prefix = ""
        else:
            ordered = pd.DataFrame(
                {"a": [min(a, b) for a, b in zip(src, dst)], "b": [max(a, b) for a, b in zip(src, dst)]}
            )
            dup_mask = ordered.duplicated(keep="first")
            order_prefix = "（无向图按无序端点对判断）"
        stats["duplicates"] = int(dup_mask.sum())
        total_duplicates += int(dup_mask.sum())
        if stats["duplicates"]:
            dup_examples = [f"{s} -> {t}" for s, t in zip(src[dup_mask].head(6), dst[dup_mask].head(6))]
            _issue(
                issues,
                "error",
                "EDGE_DUPLICATE",
                f"边表 {edge_cfg['name']} 有 {stats['duplicates']} 条重复边{order_prefix}：{_examples(dup_examples, 4)}。",
                file=edge_file,
                recommendation="先用业务主键/关系类型确认重复定义；重复边会放大度数与权重。",
            )
        loop_mask = valid & (src == dst)
        stats["self_loops"] = int(loop_mask.sum())
        total_self_loops += int(loop_mask.sum())
        allowed_loops = _effective_allow_self_loops(spec, edge_cfg)
        if stats["self_loops"]:
            if allowed_loops:
                _issue(
                    issues,
                    "info",
                    "SELF_LOOPS_ALLOWED",
                    f"边表 {edge_cfg['name']} 有 {stats['self_loops']} 条自环，profile 允许自环（已计入边数，不扣分）。",
                    file=edge_file,
                    recommendation="确认自环在业务上是否有意义（例如自己给自己发邮件）；若只是导出异常则修正后重跑。",
                )
            else:
                _issue(
                    issues,
                    "error",
                    "SELF_LOOP_NOT_ALLOWED",
                    f"边表 {edge_cfg['name']} 有 {stats['self_loops']} 条自环，但 profile 不允许自环。",
                    file=edge_file,
                    recommendation="删除自环或把 allow_self_loops 设为 true 并说明业务理由。",
                )
        weight_col = edge_cfg.get("weight_column")
        if weight_col:
            stats["weights"] = {"column": weight_col, "checked": False, "invalid": 0, "negative": 0, "zero": 0}
            if weight_col not in edge_frame.columns:
                _issue(
                    issues,
                    "error",
                    "EDGE_WEIGHT_COLUMN_MISSING",
                    f"边表 {edge_cfg['name']} 缺少配置的 weight_column {weight_col!r}。",
                    file=edge_file,
                    recommendation="修正 profile.edge.weight_column 或文件列名。",
                )
            else:
                numbers = pd.to_numeric(edge_frame[weight_col], errors="coerce")
                invalid = numbers.isna()
                negative = numbers < 0
                zero = numbers == 0
                stats["weights"].update(
                    {
                        "checked": True,
                        "invalid": int(invalid.sum()),
                        "negative": int(negative.sum()),
                        "zero": int(zero.sum()),
                        "min": float(numbers.min()) if numbers.notna().any() else None,
                        "max": float(numbers.max()) if numbers.notna().any() else None,
                    }
                )
                if stats["weights"]["invalid"]:
                    _issue(
                        issues,
                        "error",
                        "EDGE_WEIGHT_INVALID",
                        f"边表 {edge_cfg['name']} 有 {stats['weights']['invalid']} 行权重不是数字。",
                        file=edge_file,
                        recommendation="修正权重字段；不要把说明文本静默当作 0。",
                    )
                if stats["weights"]["negative"]:
                    _issue(
                        issues,
                        "error",
                        "EDGE_WEIGHT_NEGATIVE",
                        f"边表 {edge_cfg['name']} 有 {stats['weights']['negative']} 行权重为负数。",
                        file=edge_file,
                        recommendation="确认是符号约定错误还是数据错误；一般图权重应为非负。",
                    )
                if stats["weights"]["zero"]:
                    _issue(
                        issues,
                        "warning",
                        "EDGE_WEIGHT_ZERO",
                        f"边表 {edge_cfg['name']} 有 {stats['weights']['zero']} 行权重为 0。",
                        file=edge_file,
                        recommendation="确认 0 是否表示“无边/缺省”；必要时删除或改口径。",
                    )
        layer_col = edge_cfg.get("layer_column")
        if layer_col:
            stats["layers"] = {"column": layer_col, "checked": False, "empty": 0, "unknown": 0, "values": {}}
            if layer_col not in edge_frame.columns:
                _issue(
                    issues,
                    "error",
                    "EDGE_LAYER_COLUMN_MISSING",
                    f"边表 {edge_cfg['name']} 缺少配置的 layer_column {layer_col!r}。",
                    file=edge_file,
                    recommendation="修正 profile.edge.layer_column 或文件列名。",
                )
            else:
                layers = edge_frame[layer_col].astype(str).str.strip()
                stats["layers"]["checked"] = True
                stats["layers"]["empty"] = int((layers == "").sum())
                stats["layers"]["values"] = {str(k): int(v) for k, v in Counter(layers.tolist()).most_common(12)}
                if stats["layers"]["empty"]:
                    _issue(
                        issues,
                        "error",
                        "EDGE_LAYER_EMPTY",
                        f"边表 {edge_cfg['name']} 有 {stats['layers']['empty']} 行 layer 为空。",
                        file=edge_file,
                        recommendation="补全 layer 或删除该行；关系层是后续分层的分组键。",
                    )
                allowed_layers = edge_cfg.get("allowed_layers")
                if allowed_layers is not None:
                    allowed = {str(value) for value in allowed_layers}
                    unknown_mask = (layers != "") & (~layers.isin(allowed))
                    stats["layers"]["unknown"] = int(unknown_mask.sum())
                    if stats["layers"]["unknown"]:
                        unknown_values = sorted(set(layers[unknown_mask].tolist()))
                        _issue(
                            issues,
                            "error",
                            "EDGE_LAYER_UNKNOWN",
                            f"边表 {edge_cfg['name']} 有 {stats['layers']['unknown']} 行 layer 不在 allowed_layers 中：{_examples(unknown_values)}。",
                            file=edge_file,
                            recommendation="确认 layer 命名/枚举；把缺失的合法层加入 profile 的 allowed_layers。",
                        )
    if node_ids is None and not node_present:
        node_ids = used_nodes
        node_stats["count"] = len(node_ids)
        node_stats["unique_ids"] = len(node_ids)

    # ---- expectations ----
    expectations = spec.get("expectations", {})
    if "node_count" in expectations:
        actual = len(node_ids) if node_ids is not None else int(node_stats["count"])
        expected = int(expectations["node_count"])
        if actual != expected:
            _issue(
                issues,
                "error",
                "COUNT_MISMATCH_NODE",
                f"节点数 {actual} 与 profile 期望的 {expected} 不一致。",
                file="graph profile expectations.node_count",
                recommendation="确认是否漏读文件/过滤条件变化；若数据版本变更，更新 profile 的期望值。",
            )
    if "edge_count" in expectations and total_edges != int(expectations["edge_count"]):
        _issue(
            issues,
            "error",
            "COUNT_MISMATCH_EDGE",
            f"总边数 {total_edges} 与 profile 期望的 {int(expectations['edge_count'])} 不一致。",
            file="graph profile expectations.edge_count",
            recommendation="确认边表是否完整；若数据版本变更，更新 profile 的期望值。",
        )
    for edge_name, expected in expectations.get("edge_counts", {}).items():
        actual = sum(int(st.get("rows", 0)) for st in edge_stats if st.get("name") == edge_name)
        if actual != int(expected):
            _issue(
                issues,
                "error",
                "COUNT_MISMATCH_EDGE_TABLE",
                f"边表 {edge_name} 的行数 {actual} 与 profile 期望的 {int(expected)} 不一致。",
                file=f"graph profile expectations.edge_counts.{edge_name}",
                recommendation="确认该边表是否完整；若数据版本变更，更新 profile 的期望值。",
            )

    # ---- coverage ----
    isolated_nodes: set[str] = set()
    if node_ids is not None and node_present:
        isolated_nodes = node_ids - used_nodes
        if isolated_nodes:
            _issue(
                issues,
                "warning",
                "ISOLATED_NODE",
                f"节点表有 {len(isolated_nodes)} 个节点没有出现在任何边表中：{_examples(sorted(isolated_nodes), 8)}。",
                file=str(node_cfg["path"]) if node_cfg else "nodes",
                recommendation="确认这些节点是尚未发生关系的实体、采集缺失，还是可以删除的占位节点。",
            )

    # ---- checks / score ----
    check_codes = {
        "files": {"FILE_READ_ERROR", "COLUMN_COUNT_MISMATCH"},
        "node_ids": {"NODE_COLUMN_MISSING", "NODE_ID_EMPTY", "NODE_ID_DUPLICATE"},
        "node_coordinates": {"NODE_COORD_COLUMN_MISSING", "NODE_COORD_INVALID", "NODE_COORD_OUT_OF_RANGE"},
        "endpoints": {"EDGE_COLUMN_MISSING", "EDGE_ENDPOINT_EMPTY", "EDGE_UNKNOWN_NODE"},
        "duplicates": {"EDGE_DUPLICATE"},
        "self_loops": {"SELF_LOOP_NOT_ALLOWED"},
        "weights": {"EDGE_WEIGHT_COLUMN_MISSING", "EDGE_WEIGHT_INVALID", "EDGE_WEIGHT_NEGATIVE", "EDGE_WEIGHT_ZERO"},
        "layers": {"EDGE_LAYER_COLUMN_MISSING", "EDGE_LAYER_EMPTY", "EDGE_LAYER_UNKNOWN"},
        "counts": {"COUNT_MISMATCH_NODE", "COUNT_MISMATCH_EDGE", "COUNT_MISMATCH_EDGE_TABLE"},
        "coverage": {"ISOLATED_NODE"},
    }
    coords_configured = bool(node_present and node_cfg.get("latitude_column") and node_cfg.get("longitude_column"))
    weights_configured = any(cfg.get("weight_column") for cfg in spec["edges"])
    layers_configured = any(cfg.get("layer_column") for cfg in spec["edges"])
    checks: List[Dict[str, Any]] = []
    for check_id, label in CHECK_DEFS:
        if check_id == "node_ids" and not node_present:
            checks.append({"id": check_id, "label": label, "status": "skip", "detail": "未提供节点表；节点集合从边端点派生。"})
            continue
        if check_id == "node_coordinates" and not coords_configured:
            checks.append({"id": check_id, "label": label, "status": "skip", "detail": "profile 未配置坐标列。"})
            continue
        if check_id == "weights" and not weights_configured:
            checks.append({"id": check_id, "label": label, "status": "skip", "detail": "profile 未配置权重列。"})
            continue
        if check_id == "layers" and not layers_configured:
            checks.append({"id": check_id, "label": label, "status": "skip", "detail": "profile 未配置关系层。"})
            continue
        if check_id == "counts" and not expectations:
            checks.append({"id": check_id, "label": label, "status": "skip", "detail": "profile 未配置期望数量。"})
            continue
        if check_id == "coverage" and not node_present:
            checks.append({"id": check_id, "label": label, "status": "skip", "detail": "未提供节点表，无法判断孤立节点。"})
            continue
        status, detail = _check_status(issues, check_codes[check_id])
        if status == "pass":
            if check_id == "files":
                detail = "所有声明的节点/边表文件均可读取。"
            elif check_id == "node_ids":
                detail = f"{node_stats['unique_ids']:,} 个唯一节点 ID，无空值。"
            elif check_id == "endpoints":
                detail = f"{total_edges:,} 条边；端点引用检查" + ("通过。" if endpoint_reference_possible else "已跳过（无节点主表）。")
            elif check_id == "duplicates":
                detail = "无重复边。"
            elif check_id == "self_loops":
                detail = f"允许自环；共 {total_self_loops:,} 条。" if total_self_loops else "无自环。"
            elif check_id == "weights":
                detail = "权重均可解析且非负。"
            elif check_id == "layers":
                detail = "关系层非空；枚举值检查通过。"
            elif check_id == "counts":
                detail = "节点数/边数与 profile 期望一致。"
            elif check_id == "coverage":
                detail = "所有节点都出现在至少一条边中。" if not isolated_nodes else "存在孤立节点。"
            elif check_id == "node_coordinates":
                detail = "坐标可解析；范围检查通过。"
        checks.append({"id": check_id, "label": label, "status": status, "detail": detail})

    counts = Counter(str(item.get("severity", "info")) for item in issues)
    errors = int(counts.get("error", 0))
    warnings = int(counts.get("warning", 0))
    quality_score = round(max(0.0, 100.0 - 8.0 * errors - 2.0 * warnings), 1)
    check_counts = Counter(str(item.get("status", "pass")) for item in checks)
    summary = {
        "nodes": len(node_ids) if node_ids is not None else int(node_stats["count"]),
        "edges": total_edges,
        "edge_tables": len(edge_stats),
        "isolated_nodes": len(isolated_nodes),
        "self_loops": total_self_loops,
        "duplicate_edges": total_duplicates,
        "node_table_present": node_present,
        "quality_score": quality_score,
        "issue_counts": {key: int(counts.get(key, 0)) for key in ("error", "warning", "info")},
        "checks": {key: int(check_counts.get(key, 0)) for key in ("pass", "warn", "fail", "skip")},
    }
    return {
        "meta": {"generated_at": _iso_now(), "version": VERSION, "mode": "network", "layout": GRAPH_LAYOUT},
        "graph_profile": spec,
        "dataset": {"root": str(dataset_root), "name": dataset_root.name, "note": note},
        "summary": summary,
        "nodes": node_stats,
        "edges": edge_stats,
        "checks": checks,
        "issues": issues,
        "files": files_read,
        "source_hashes": file_hashes,
    }
