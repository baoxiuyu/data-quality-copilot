"""Semantic validation for multiplex transport-network datasets.

A single CSV profiler cannot answer the questions that matter for a network:
does every edge endpoint exist in the node table, is every declared line
present in the edge list, do the 325 disruption records match 325 disruption
files, and are the files internally consistent?  This module reads a dataset
directory with the London Multiplex Transport layout:

    *nodes*.txt                      nodeID nodeLabel nodeLat nodeLong
    *layers*.txt                     layerID layerLabel
    *raw*.edges                      line stationA stationB (header-less)
    *multiplex*.edges                 layer nodeA nodeB weight (header-less)
    *disruptions*_summary.txt        #DISRUP_ID LAYER STATION_A STATION_B FREQ% DAMAGED%
    Disruptions/<...>_DISR*.edges     layer nodeA nodeB weight (header-less)

All checks are deterministic and read-only.  A dataset profile JSON can pin
expected counts, line names and a London bounding box; missing profile values
mean "do not enforce that specific expectation, only structural validity".
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

import pandas as pd

from .reference import VERSION

DEFAULT_NETWORK_PROFILE: Dict[str, Any] = {
    "name": "generic-network",
    "version": "1.0",
    "description": "通用网络数据体检：只检查结构与引用完整性，不假定具体线路名或数量。",
    "expected_raw_lines": None,
    "expected_node_count": None,
    "expected_raw_edge_count": None,
    "expected_aggregated_layer_count": None,
    "expected_multiplex_edge_count": None,
    "expected_disruption_count": None,
    "lat_range": None,
    "lon_range": None,
}

_PROFILE_KEYS = set(DEFAULT_NETWORK_PROFILE)
_COUNT_KEYS = {
    "expected_node_count",
    "expected_raw_edge_count",
    "expected_aggregated_layer_count",
    "expected_multiplex_edge_count",
    "expected_disruption_count",
}


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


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
            "file": file,
            "row": row,
            "entity": entity,
            "message": message,
            "recommendation": recommendation,
        }
    )


def _examples(items: Sequence[Any], limit: int = 5) -> str:
    values = [str(item) for item in items]
    if not values:
        return "—"
    more = len(values) - limit
    text = "、".join(values[:limit])
    return text + (f" 等共 {len(values)} 个" if more > 0 else "")


def _add_sample(lines: List[str], line_no: int, limit: int = 3) -> None:
    if len(lines) < limit:
        lines.append(str(line_no))


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_text(path: Path, issues: List[Dict[str, Any]], code: str) -> str | None:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        _issue(
            issues,
            "error",
            code,
            f"文件不是有效的 UTF-8：{exc}",
            file=path.name,
            recommendation="用 UTF-8/UTF-8 BOM 重新导出该文件；不要直接改扩展名。",
        )
        return None
    except OSError as exc:
        _issue(issues, "error", code, f"文件无法读取：{exc}", file=path.name)
        return None


def default_network_profile() -> Dict[str, Any]:
    return copy.deepcopy(DEFAULT_NETWORK_PROFILE)


def load_network_profile(path: str | Path | None) -> Dict[str, Any]:
    """Load an optional network expectation profile; missing keys use defaults."""
    if path is None:
        return default_network_profile()
    raw_path = Path(path)
    if not raw_path.exists():
        raise FileNotFoundError(f"找不到网络数据集 profile：{raw_path}")
    try:
        payload = json.loads(raw_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"网络 profile JSON 无法解析：{exc}") from exc
    if not isinstance(payload, Mapping):
        raise ValueError("网络 profile 顶层必须是 JSON 对象")
    unknown = set(payload) - _PROFILE_KEYS
    if unknown:
        raise ValueError("网络 profile 包含未知字段：" + ", ".join(sorted(unknown)))
    merged = copy.deepcopy(DEFAULT_NETWORK_PROFILE)
    merged.update({key: copy.deepcopy(value) for key, value in payload.items()})
    for key in ("name", "version", "description"):
        if not isinstance(merged[key], str) or not merged[key].strip():
            raise ValueError(f"网络 profile 字段 {key} 必须是非空字符串")
    for key in _COUNT_KEYS:
        value = merged[key]
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"网络 profile 字段 {key} 必须是非负整数或 null")
    lines = merged["expected_raw_lines"]
    if lines is not None:
        if (
            not isinstance(lines, list)
            or not all(isinstance(item, str) and item.strip() for item in lines)
            or len(set(lines)) != len(lines)
        ):
            raise ValueError("网络 profile 字段 expected_raw_lines 必须是不重复的非空字符串列表或 null")
    for key in ("lat_range", "lon_range"):
        bounds = merged[key]
        if bounds is None:
            continue
        if (
            not isinstance(bounds, list)
            or len(bounds) != 2
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in bounds)
            or bounds[0] >= bounds[1]
        ):
            raise ValueError(f"网络 profile 字段 {key} 必须是 [下限, 上限] 且下限小于上限")
    return merged


def discover_network_files(root: Path) -> Dict[str, Any]:
    """Find the conventional files in a network dataset directory."""
    root = Path(root)
    if not root.is_dir():
        raise FileNotFoundError(f"网络数据集目录不存在：{root}")
    files = [p for p in root.iterdir() if p.is_file()]
    dirs = [p for p in root.iterdir() if p.is_dir()]
    nodes = next(
        (p for p in files if "node" in p.name.lower() and p.suffix.lower() in (".txt", ".tsv", ".csv")),
        None,
    )
    layer_candidates = [
        p for p in files if "layer" in p.name.lower() and p.suffix.lower() in (".txt", ".csv")
    ]
    layers = layer_candidates[0] if layer_candidates else None
    edge_files = [p for p in files if p.suffix.lower() == ".edges"]
    raw_candidates = [p for p in edge_files if "raw" in p.name.lower()]
    if not raw_candidates:
        raw_candidates = [p for p in edge_files if "multiplex" not in p.name.lower()]
    raw_edges = sorted(raw_candidates, key=lambda p: p.name.lower())[0] if raw_candidates else None
    multiplex = next((p for p in edge_files if "multiplex" in p.name.lower()), None)
    summaries = [
        p
        for p in files
        if "summary" in p.name.lower()
        and "disruption" in p.name.lower()
        and p.suffix.lower() in (".txt", ".csv")
    ]
    summary = summaries[0] if summaries else None
    disruption_dir = next((p for p in dirs if p.name.lower() == "disruptions"), None)
    if disruption_dir is None:
        disruption_dir = next((p for p in dirs if "disrupt" in p.name.lower()), None)
    return {
        "root": root,
        "nodes": nodes,
        "layers": layers,
        "raw_edges": raw_edges,
        "multiplex": multiplex,
        "summary": summary,
        "disruptions_dir": disruption_dir,
    }


def _parse_nodes(
    path: Path, issues: List[Dict[str, Any]], profile: Mapping[str, Any]
) -> tuple[set[int], set[str], Dict[str, Any]]:
    stats: Dict[str, Any] = {
        "file": path.name,
        "rows": 0,
        "unique_ids": 0,
        "unique_labels": 0,
        "duplicate_ids": 0,
        "duplicate_labels": 0,
        "missing": {},
        "invalid_id": 0,
        "invalid_coordinates": 0,
        "out_of_bounds": 0,
        "lat_range": None,
        "lon_range": None,
        "sha256": _hash_file(path),
    }
    ids: set[int] = set()
    labels: set[str] = set()
    try:
        df = pd.read_csv(path, sep=r"\s+", dtype=str, keep_default_na=False)
    except Exception as exc:  # pandas parser error varies by version
        _issue(issues, "error", "NODE_READ", f"节点表无法解析：{exc}", file=path.name)
        return ids, labels, stats
    needed = ["nodeID", "nodeLabel", "nodeLat", "nodeLong"]
    missing_cols = [col for col in needed if col not in df.columns]
    if missing_cols:
        _issue(
            issues,
            "error",
            "NODE_COLUMNS",
            "节点表缺少列：" + ", ".join(missing_cols),
            file=path.name,
            recommendation="表头应为 nodeID nodeLabel nodeLat nodeLong。",
        )
        return ids, labels, stats
    stats["rows"] = len(df)
    stats["missing"] = {col: int((df[col].astype(str).str.strip() == "").sum()) for col in needed}
    for col, count in stats["missing"].items():
        if count:
            _issue(
                issues,
                "error",
                "NODE_MISSING",
                f"节点表列 {col} 有 {count} 个空值",
                file=path.name,
                entity=col,
            )
    invalid_id_rows: List[int] = []
    id_counts: Counter[int] = Counter()
    for index, raw_id in enumerate(df["nodeID"].tolist(), start=2):
        try:
            value = int(str(raw_id).strip())
        except (TypeError, ValueError):
            invalid_id_rows.append(index)
            continue
        id_counts[value] += 1
    if invalid_id_rows:
        stats["invalid_id"] = len(invalid_id_rows)
        _issue(
            issues,
            "error",
            "NODE_ID_INVALID",
            f"nodeID 不是整数：{len(invalid_id_rows)} 行（如 {_examples(invalid_id_rows)}）",
            file=path.name,
            recommendation="nodeID 必须是稳定整数；不要用显示标签代替主键。",
        )
    ids = set(id_counts)
    stats["unique_ids"] = len(ids)
    stats["duplicate_ids"] = sum(count - 1 for count in id_counts.values() if count > 1)
    if stats["duplicate_ids"]:
        dups = [value for value, count in id_counts.items() if count > 1]
        _issue(
            issues,
            "error",
            "NODE_ID_DUPLICATE",
            f"nodeID 重复 {dups} 等 {len(dups)} 个值",
            file=path.name,
            recommendation="每个站点应有唯一 nodeID；先消歧再建图。",
        )
    labels_raw = [str(value).strip() for value in df["nodeLabel"].tolist()]
    label_counts = Counter(labels_raw)
    labels = set(labels_raw)
    stats["unique_labels"] = len(labels)
    stats["duplicate_labels"] = sum(count - 1 for count in label_counts.values() if count > 1)
    if "" in labels:
        _issue(issues, "error", "NODE_LABEL_MISSING", "nodeLabel 有空值", file=path.name)
    if stats["duplicate_labels"]:
        dups = [value for value, count in label_counts.items() if count > 1 and value]
        _issue(
            issues,
            "error",
            "NODE_LABEL_DUPLICATE",
            "nodeLabel 重复：" + _examples(dups),
            file=path.name,
            recommendation="站点名不是主键时也不能重复；请确认是否同站异名/同名异站。",
        )
    lat = pd.to_numeric(df["nodeLat"], errors="coerce")
    lon = pd.to_numeric(df["nodeLong"], errors="coerce")
    invalid_coord = int((lat.isna() | lon.isna()).sum())
    stats["invalid_coordinates"] = invalid_coord
    if invalid_coord:
        _issue(
            issues,
            "error",
            "NODE_COORD_INVALID",
            f"nodeLat/nodeLong 有 {invalid_coord} 行不是数字或为空",
            file=path.name,
        )
    valid_coords = pd.DataFrame({"lat": lat, "lon": lon}).dropna()
    if not valid_coords.empty:
        stats["lat_range"] = [round(float(valid_coords["lat"].min()), 6), round(float(valid_coords["lat"].max()), 6)]
        stats["lon_range"] = [round(float(valid_coords["lon"].min()), 6), round(float(valid_coords["lon"].max()), 6)]
    outside = pd.Series(False, index=df.index)
    outside |= (lat < -90) | (lat > 90) | (lon < -180) | (lon > 180)
    lat_range = profile.get("lat_range")
    lon_range = profile.get("lon_range")
    if lat_range:
        outside |= (lat < lat_range[0]) | (lat > lat_range[1])
    if lon_range:
        outside |= (lon < lon_range[0]) | (lon > lon_range[1])
    stats["out_of_bounds"] = int(outside.sum())
    if stats["out_of_bounds"]:
        _issue(
            issues,
            "error",
            "NODE_COORD_RANGE",
            f"{stats['out_of_bounds']} 个坐标超出允许范围"
            + (f"（lat {lat_range}，lon {lon_range}）" if lat_range and lon_range else ""),
            file=path.name,
            recommendation="检查经纬度是否反了、用了投影坐标，或是否混入了非本区域站点。",
        )
    expected = profile.get("expected_node_count")
    if expected is not None and stats["rows"] != expected:
        _issue(
            issues,
            "error",
            "NODE_COUNT_MISMATCH",
            f"节点数 {stats['rows']}，数据 profile 期望 {expected}",
            file=path.name,
        )
    return ids, labels, stats


def _parse_layers(
    path: Path, issues: List[Dict[str, Any]], profile: Mapping[str, Any]
) -> tuple[set[int], List[Dict[str, Any]], Dict[str, Any]]:
    stats: Dict[str, Any] = {"file": path.name, "rows": 0, "ids": [], "labels": [], "sha256": _hash_file(path)}
    text = _read_text(path, issues, "LAYERS_READ")
    if text is None:
        return set(), [], stats
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        _issue(issues, "error", "LAYERS_EMPTY", "层清单为空", file=path.name)
        return set(), [], stats
    header = lines[0].split()
    if header[:2] != ["layerID", "layerLabel"]:
        _issue(
            issues,
            "error",
            "LAYERS_COLUMNS",
            "层清单表头应为 layerID layerLabel",
            file=path.name,
            entity=lines[0],
        )
    rows: List[Dict[str, Any]] = []
    ids: set[int] = set()
    duplicates = 0
    for line_no, line in enumerate(lines[1:], start=2):
        parts = line.split(maxsplit=1)
        if len(parts) != 2:
            _issue(issues, "error", "LAYERS_MALFORMED", "层清单行格式错误", file=path.name, row=line_no)
            continue
        try:
            layer_id = int(parts[0])
        except ValueError:
            _issue(issues, "error", "LAYER_ID_INVALID", f"layerID 不是整数：{parts[0]!r}", file=path.name, row=line_no)
            continue
        if layer_id in ids:
            duplicates += 1
        ids.add(layer_id)
        rows.append({"layer_id": layer_id, "label": parts[1].strip()})
    stats["rows"] = len(rows)
    stats["ids"] = sorted(ids)
    stats["labels"] = [row["label"] for row in rows]
    if duplicates:
        _issue(issues, "error", "LAYER_ID_DUPLICATE", f"layerID 重复 {duplicates} 次", file=path.name)
    expected = profile.get("expected_aggregated_layer_count")
    if expected is not None and stats["rows"] != expected:
        _issue(
            issues,
            "error",
            "LAYER_COUNT_MISMATCH",
            f"聚合层清单 {stats['rows']} 行，数据 profile 期望 {expected}",
            file=path.name,
        )
    return ids, rows, stats


def _parse_edges(path: Path, issues: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Parse a header-less whitespace edges file (3 or 4 columns)."""
    # This helper is used only for the 3-column raw list; disruption/multiplex
    # files have their own validators because they need semantic checks.
    raise NotImplementedError


def _read_lines(path: Path, issues: List[Dict[str, Any]], code: str) -> List[str] | None:
    text = _read_text(path, issues, code)
    return None if text is None else text.splitlines()


def _parse_raw_edges(
    path: Path,
    issues: List[Dict[str, Any]],
    profile: Mapping[str, Any],
    node_labels: set[str],
) -> Dict[str, Any]:
    stats: Dict[str, Any] = {
        "file": path.name,
        "rows": 0,
        "parsed_rows": 0,
        "line_counts": {},
        "unique_lines": 0,
        "nodes_covered": 0,
        "self_loops": 0,
        "duplicate_edges": 0,
        "unknown_stations": 0,
        "unknown_lines": 0,
        "sha256": _hash_file(path),
    }
    lines = _read_lines(path, issues, "RAW_EDGE_READ")
    if lines is None:
        return stats
    malformed: List[int] = []
    station_unknown: Counter[str] = Counter()
    line_unknown: Counter[str] = Counter()
    line_counts: Counter[str] = Counter()
    seen: set[tuple[str, str, str]] = set()
    nodes: set[str] = set()
    duplicates = 0
    self_loops = 0
    for line_no, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split()
        stats["rows"] += 1
        if len(parts) != 3:
            _add_sample(malformed, line_no)
            continue
        line_name, a, b = parts
        stats["parsed_rows"] += 1
        line_counts[line_name] += 1
        nodes.update([a, b])
        if a == b:
            self_loops += 1
        if a not in node_labels:
            station_unknown[a] += 1
        if b not in node_labels:
            station_unknown[b] += 1
        key = (line_name, min(a, b), max(a, b))
        if key in seen:
            duplicates += 1
        else:
            seen.add(key)
    stats["line_counts"] = dict(sorted(line_counts.items()))
    stats["unique_lines"] = len(line_counts)
    stats["nodes_covered"] = len(nodes)
    stats["self_loops"] = self_loops
    stats["duplicate_edges"] = duplicates
    stats["unknown_stations"] = len(station_unknown)
    stats["unknown_lines"] = len(line_unknown)
    if malformed:
        _issue(
            issues,
            "error",
            "RAW_EDGE_MALFORMED",
            f"原始边表有 {len(malformed)} 行不是 3 列（行首 {_examples(malformed)}）",
            file=path.name,
            recommendation="应逐行是 `Line StationA StationB`；站名若含空格会破坏该格式。",
        )
    if station_unknown:
        _issue(
            issues,
            "error",
            "RAW_EDGE_STATION_UNKNOWN",
            "原始边表引用了节点表不存在的站点："
            + _examples(sorted(station_unknown)),
            file=path.name,
            recommendation="先统一站名拼写/别名，或回节点表补站点；不要在边表里保留孤儿引用。",
        )
    if self_loops:
        _issue(
            issues,
            "error",
            "RAW_EDGE_SELF_LOOP",
            f"原始边表有 {self_loops} 条自环（某条线路上站到本站）",
            file=path.name,
        )
    if duplicates:
        _issue(
            issues,
            "error",
            "RAW_EDGE_DUPLICATE",
            f"原始边表有 {duplicates} 条同线路重复无向边",
            file=path.name,
            recommendation="确认是并行边/环线数据，还是重复录入；若是前者请在 schema 里显式说明。",
        )
    expected_lines = profile.get("expected_raw_lines")
    if expected_lines is not None:
        expected_set = set(expected_lines)
        missing_lines = sorted(expected_set - set(line_counts))
        extra_lines = sorted(set(line_counts) - expected_set)
        if missing_lines:
            _issue(
                issues,
                "error",
                "RAW_EDGE_LINE_MISSING",
                "数据 profile 中的线路未在原始边表出现：" + _examples(missing_lines),
                file=path.name,
            )
        if extra_lines:
            _issue(
                issues,
                "error",
                "RAW_EDGE_LINE_UNKNOWN",
                "原始边表出现 profile 未登记的线路：" + _examples(extra_lines),
                file=path.name,
            )
    expected_edges = profile.get("expected_raw_edge_count")
    if expected_edges is not None and stats["parsed_rows"] != expected_edges:
        _issue(
            issues,
            "error",
            "RAW_EDGE_COUNT_MISMATCH",
            f"原始边表 {stats['parsed_rows']} 条边，数据 profile 期望 {expected_edges}",
            file=path.name,
        )
    return stats


def _parse_multiplex(
    path: Path,
    issues: List[Dict[str, Any]],
    profile: Mapping[str, Any],
    node_ids: set[int],
    layer_ids: set[int],
) -> Dict[str, Any]:
    stats: Dict[str, Any] = {
        "file": path.name,
        "rows": 0,
        "layers": {},
        "nodes_covered": 0,
        "min_weight": None,
        "max_weight": None,
        "duplicate_edges": 0,
        "self_loops": 0,
        "unknown_nodes": 0,
        "unknown_layers": 0,
        "sha256": _hash_file(path),
    }
    lines = _read_lines(path, issues, "MUX_READ")
    if lines is None:
        return stats
    malformed = 0
    bad_int = 0
    unknown_nodes: Counter[int] = Counter()
    unknown_layers: Counter[int] = Counter()
    layers: Counter[int] = Counter()
    nodes: set[int] = set()
    seen: set[tuple[int, int, int]] = set()
    duplicates = 0
    self_loops = 0
    bad_weights = 0
    weights: List[int] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split()
        if len(parts) != 4:
            malformed += 1
            continue
        try:
            layer, a, b, weight = (int(value) for value in parts)
        except ValueError:
            bad_int += 1
            continue
        stats["rows"] += 1
        layers[layer] += 1
        nodes.update([a, b])
        if weight <= 0:
            bad_weights += 1
        weights.append(weight)
        if a == b:
            self_loops += 1
        if a not in node_ids:
            unknown_nodes[a] += 1
        if b not in node_ids:
            unknown_nodes[b] += 1
        if layer_ids and layer not in layer_ids:
            unknown_layers[layer] += 1
        key = (layer, min(a, b), max(a, b))
        if key in seen:
            duplicates += 1
        else:
            seen.add(key)
    stats["layers"] = {str(k): v for k, v in sorted(layers.items())}
    stats["nodes_covered"] = len(nodes)
    stats["self_loops"] = self_loops
    stats["duplicate_edges"] = duplicates
    stats["unknown_nodes"] = len(unknown_nodes)
    stats["unknown_layers"] = len(unknown_layers)
    if weights:
        stats["min_weight"] = min(weights)
        stats["max_weight"] = max(weights)
    if malformed:
        _issue(issues, "error", "MUX_MALFORMED", f"多重网络有 {malformed} 行不是 4 列", file=path.name)
    if bad_int:
        _issue(issues, "error", "MUX_NONINT", f"多重网络有 {bad_int} 行包含非整数值", file=path.name)
    if unknown_nodes:
        _issue(
            issues,
            "error",
            "MUX_NODE_UNKNOWN",
            "多重网络引用了节点表不存在的 nodeID：" + _examples(sorted(unknown_nodes)),
            file=path.name,
        )
    if unknown_layers:
        _issue(
            issues,
            "error",
            "MUX_LAYER_UNKNOWN",
            "多重网络使用了层清单未登记的 layerID：" + _examples(sorted(unknown_layers)),
            file=path.name,
        )
    if duplicates:
        _issue(issues, "error", "MUX_DUPLICATE", f"多重网络有 {duplicates} 条同层重复无向边", file=path.name)
    if self_loops:
        _issue(issues, "error", "MUX_SELF_LOOP", f"多重网络有 {self_loops} 条自环", file=path.name)
    if bad_weights:
        _issue(issues, "error", "MUX_WEIGHT_INVALID", f"多重网络有 {bad_weights} 条边权重 ≤ 0", file=path.name)
    expected = profile.get("expected_multiplex_edge_count")
    if expected is not None and stats["rows"] != expected:
        _issue(
            issues,
            "error",
            "MUX_COUNT_MISMATCH",
            f"多重网络 {stats['rows']} 条边，数据 profile 期望 {expected}",
            file=path.name,
        )
    if node_ids and nodes and nodes != node_ids:
        missing = node_ids - nodes
        if missing:
            _issue(
                issues,
                "warning",
                "MUX_NODES_MISSING",
                f"节点表中有 {len(missing)} 个节点没有出现在多重网络边表",
                file=path.name,
                recommendation="确认这些站点是否离网、停用，或应补入派生网络。",
            )
    return stats


def _parse_disruption_summary(
    path: Path,
    issues: List[Dict[str, Any]],
    profile: Mapping[str, Any],
    node_labels: set[str],
    raw_lines: set[str],
) -> tuple[Dict[str, str], Dict[str, Any]]:
    stats: Dict[str, Any] = {
        "file": path.name,
        "rows": 0,
        "ids": [],
        "layers": {},
        "self_loops": 0,
        "unknown_layers": 0,
        "unknown_stations": 0,
        "frequency_min": None,
        "frequency_max": None,
        "damaged_min": None,
        "damaged_max": None,
        "sha256": _hash_file(path),
    }
    lines = _read_lines(path, issues, "DISR_SUMMARY_READ")
    if lines is None:
        return {}, stats
    content = [line.strip() for line in lines if line.strip()]
    if not content:
        _issue(issues, "error", "DISR_SUMMARY_EMPTY", "中断摘要为空", file=path.name)
        return {}, stats
    header = content[0].lstrip("#").split()
    if header[:6] != ["DISRUP_ID", "LAYER", "STATION_A", "STATION_B", "FREQUENCY%", "DAMAGED_NODES%"]:
        _issue(
            issues,
            "error",
            "DISR_SUMMARY_HEADER",
            "中断摘要表头应为 #DISRUP_ID LAYER STATION_A STATION_B FREQUENCY% DAMAGED_NODES%",
            file=path.name,
            entity=content[0],
        )
    id_to_layer: Dict[str, str] = {}
    malformed: List[int] = []
    bad_id: List[str] = []
    dup_ids: List[str] = []
    unknown_layers: set[str] = set()
    unknown_stations: set[str] = set()
    self_loops: List[str] = []
    bad_percent = 0
    layers_count: Counter[str] = Counter()
    freq_values: List[float] = []
    damaged_values: List[float] = []
    for line_no, line in enumerate(content[1:], start=2):
        parts = line.split()
        if len(parts) != 6:
            _add_sample(malformed, line_no)
            continue
        disr_id, layer, a, b, freq, damaged = parts
        stats["rows"] += 1
        if not re.fullmatch(r"DISR\d+", disr_id):
            bad_id.append(disr_id)
        if disr_id in id_to_layer:
            dup_ids.append(disr_id)
        id_to_layer[disr_id] = layer
        layers_count[layer] += 1
        if raw_lines and layer not in raw_lines:
            unknown_layers.add(layer)
        if a not in node_labels:
            unknown_stations.add(a)
        if b not in node_labels:
            unknown_stations.add(b)
        if a == b:
            self_loops.append(disr_id)
        try:
            fval = float(freq)
            dval = float(damaged)
        except ValueError:
            bad_percent += 1
            continue
        freq_values.append(fval)
        damaged_values.append(dval)
        if not (0 <= fval <= 100 and 0 <= dval <= 100):
            bad_percent += 1
    stats["ids"] = list(id_to_layer)
    stats["layers"] = dict(sorted(layers_count.items()))
    stats["self_loops"] = len(self_loops)
    stats["unknown_layers"] = len(unknown_layers)
    stats["unknown_stations"] = len(unknown_stations)
    if freq_values:
        stats["frequency_min"] = min(freq_values)
        stats["frequency_max"] = max(freq_values)
    if damaged_values:
        stats["damaged_min"] = min(damaged_values)
        stats["damaged_max"] = max(damaged_values)
    if malformed:
        _issue(
            issues,
            "error",
            "DISR_SUMMARY_MALFORMED",
            f"中断摘要有 {len(malformed)} 行不是 6 列（行首 {_examples(malformed)}）",
            file=path.name,
        )
    if bad_id:
        _issue(
            issues,
            "error",
            "DISR_SUMMARY_ID_INVALID",
            "中断摘要存在非 DISR<数字> 的 ID：" + _examples(bad_id),
            file=path.name,
        )
    if dup_ids:
        _issue(
            issues,
            "error",
            "DISR_SUMMARY_ID_DUPLICATE",
            "中断摘要 ID 重复：" + _examples(sorted(set(dup_ids))),
            file=path.name,
        )
    if unknown_layers:
        _issue(
            issues,
            "error",
            "DISR_SUMMARY_LAYER_UNKNOWN",
            "中断摘要引用了原始边表不存在的线路：" + _examples(sorted(unknown_layers)),
            file=path.name,
        )
    if unknown_stations:
        _issue(
            issues,
            "error",
            "DISR_SUMMARY_STATION_UNKNOWN",
            "中断摘要引用了节点表不存在的站点：" + _examples(sorted(unknown_stations)),
            file=path.name,
        )
    if self_loops:
        _issue(
            issues,
            "warning",
            "DISR_SUMMARY_SELF_LOOP",
            "中断摘要中有两端站点相同的记录（如 DISR338 wimbledon→wimbledon）；需业务确认是站内中断还是记录错误",
            file=path.name,
            recommendation="确认该中断是否应为站内事件；若是录入错误，修正源数据或排除该 DISR 后重跑。",
        )
    if bad_percent:
        _issue(
            issues,
            "error",
            "DISR_SUMMARY_PERCENT_INVALID",
            f"中断摘要有 {bad_percent} 行 FREQUENCY% / DAMAGED_NODES% 非数字或超出 0–100",
            file=path.name,
        )
    expected = profile.get("expected_disruption_count")
    if expected is not None and stats["rows"] != expected:
        _issue(
            issues,
            "error",
            "DISR_SUMMARY_COUNT_MISMATCH",
            f"中断摘要 {stats['rows']} 行，数据 profile 期望 {expected}",
            file=path.name,
        )
    return id_to_layer, stats


def _parse_disruption_files(
    directory: Path,
    issues: List[Dict[str, Any]],
    summary_ids: Mapping[str, str],
    node_ids: set[int],
    layer_ids: set[int],
    profile: Mapping[str, Any],
) -> Dict[str, Any]:
    stats: Dict[str, Any] = {
        "dir": directory.name if directory else "",
        "file_count": 0,
        "matched_files": 0,
        "total_edges": 0,
        "min_edges": None,
        "max_edges": None,
        "malformed_rows": 0,
        "unknown_nodes": 0,
        "unknown_layers": 0,
        "self_loops": 0,
        "duplicate_edges": 0,
        "bad_weights": 0,
        "missing_files": [],
        "extra_files": [],
        "id_to_file": {},
    }
    if not directory or not directory.is_dir():
        _issue(
            issues,
            "error",
            "DISR_DIR_MISSING",
            "找不到 Disruptions 目录（用于存放每个中断场景的 multiplex 边表）",
            file=directory.name if directory else "",
        )
        return stats
    files = sorted(directory.glob("*.edges"), key=lambda p: p.name.lower())
    stats["file_count"] = len(files)
    id_to_file: Dict[str, Path] = {}
    extra: List[str] = []
    for file in files:
        match = re.search(r"(DISR\d+)", file.name, flags=re.IGNORECASE)
        if not match:
            extra.append(file.name)
            continue
        disr_id = match.group(1).upper()
        if disr_id in id_to_file:
            extra.append(file.name)
        else:
            id_to_file[disr_id] = file
    stats["id_to_file"] = {key: value.name for key, value in id_to_file.items()}
    missing = sorted(set(summary_ids) - set(id_to_file))
    extra_ids = sorted(set(id_to_file) - set(summary_ids))
    stats["missing_files"] = missing
    stats["extra_files"] = extra_ids + extra
    stats["matched_files"] = len(set(summary_ids) & set(id_to_file))
    if missing:
        _issue(
            issues,
            "error",
            "DISR_FILE_MISSING",
            f"中断摘要中有 {len(missing)} 个 ID 没有对应边表文件：" + _examples(missing),
            file=directory.name,
        )
    if extra_ids or extra:
        _issue(
            issues,
            "error",
            "DISR_FILE_EXTRA",
            f"Disruptions 中有 {len(extra_ids) + len(extra)} 个未在摘要登记的文件："
            + _examples(extra_ids + extra),
            file=directory.name,
        )
    edge_counts: List[int] = []
    for disr_id, file in id_to_file.items():
        lines = _read_lines(file, issues, "DISR_FILE_READ")
        if lines is None:
            continue
        if not any(line.strip() for line in lines):
            _issue(issues, "error", "DISR_FILE_EMPTY", "中断边表文件为空", file=file.name, entity=disr_id)
            continue
        seen: set[tuple[int, int, int]] = set()
        file_edges = 0
        for line_no, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            parts = stripped.split()
            if len(parts) != 4:
                stats["malformed_rows"] += 1
                continue
            try:
                layer, a, b, weight = (int(value) for value in parts)
            except ValueError:
                stats["malformed_rows"] += 1
                continue
            file_edges += 1
            stats["total_edges"] += 1
            if layer_ids and layer not in layer_ids:
                stats["unknown_layers"] += 1
            if node_ids and (a not in node_ids or b not in node_ids):
                stats["unknown_nodes"] += 1
            if a == b:
                stats["self_loops"] += 1
            if weight <= 0:
                stats["bad_weights"] += 1
            key = (layer, min(a, b), max(a, b))
            if key in seen:
                stats["duplicate_edges"] += 1
            else:
                seen.add(key)
        edge_counts.append(file_edges)
    if edge_counts:
        stats["min_edges"] = min(edge_counts)
        stats["max_edges"] = max(edge_counts)
    if stats["malformed_rows"]:
        _issue(
            issues,
            "error",
            "DISR_FILE_MALFORMED",
            f"中断边表共有 {stats['malformed_rows']} 行不是 4 个整数（layerID nodeA nodeB weight）",
            file=directory.name,
            recommendation="检查中断文件是否与 multiplex 边表一致，或是否混入了非数字权重。",
        )
    if stats["unknown_layers"]:
        _issue(
            issues,
            "error",
            "DISR_FILE_LAYER_UNKNOWN",
            f"中断边表共有 {stats['unknown_layers']} 行使用了层清单未登记的 layerID",
            file=directory.name,
        )
    if stats["unknown_nodes"]:
        _issue(
            issues,
            "error",
            "DISR_FILE_NODE_UNKNOWN",
            f"中断边表共有 {stats['unknown_nodes']} 行使用了节点表不存在的 nodeID",
            file=directory.name,
        )
    if stats["self_loops"]:
        _issue(issues, "error", "DISR_FILE_SELF_LOOP", f"中断边表共有 {stats['self_loops']} 条自环", file=directory.name)
    if stats["duplicate_edges"]:
        _issue(
            issues,
            "error",
            "DISR_FILE_DUPLICATE",
            f"中断边表共有 {stats['duplicate_edges']} 条同层重复无向边",
            file=directory.name,
        )
    if stats["bad_weights"]:
        _issue(
            issues,
            "error",
            "DISR_FILE_WEIGHT_INVALID",
            f"中断边表共有 {stats['bad_weights']} 条边权重 ≤ 0",
            file=directory.name,
        )
    expected_files = profile.get("expected_disruption_count")
    if expected_files is not None and stats["matched_files"] != expected_files:
        _issue(
            issues,
            "error",
            "DISR_FILE_COUNT_MISMATCH",
            f"匹配的中断文件 {stats['matched_files']} 个，数据 profile 期望 {expected_files}",
            file=directory.name,
        )
    return stats


def _checks(issues: Sequence[Mapping[str, Any]], summary: Mapping[str, Any]) -> List[Dict[str, str]]:
    groups = [
        ("nodes", "节点表：ID、标签与坐标", ("NODE_",), "node"),
        ("coverage", "全网节点覆盖", ("NODE_ISOLATED",), "coverage"),
        ("raw", "原始边表：结构、站点、线路、重复", ("RAW_EDGE_",), "raw"),
        ("layers", "聚合层清单", ("LAYERS_", "LAYER_"), "layers"),
        ("multiplex", "多重网络：节点、层、权重、重复", ("MUX_",), "multiplex"),
        ("summary", "中断摘要：字段、ID、层、站点、百分比", ("DISR_SUMMARY_",), "summary"),
        ("disruption_files", "中断图文件：对应、结构、节点 ID、层", ("DISR_FILE_", "DISR_DIR_", "DISR_FILES_"), "files"),
    ]
    # NODE_ISOLATED belongs to coverage, not the node-table structural check.
    out: List[Dict[str, str]] = []
    for check_id, label, prefixes, _key in groups:
        if check_id == "nodes":
            relevant = [i for i in issues if str(i.get("code", "")).startswith("NODE_") and i.get("code") != "NODE_ISOLATED"]
        else:
            relevant = [i for i in issues if str(i.get("code", "")).startswith(prefixes)]
        severities = {str(i.get("severity")) for i in relevant}
        status = "fail" if "error" in severities else "warn" if "warning" in severities else "pass"
        detail = f"{len(relevant)} 条问题" if relevant else "通过"
        out.append({"id": check_id, "label": label, "status": status, "detail": detail})
    out.insert(
        2,
        {
            "id": "file_presence",
            "label": "必需/约定文件是否齐全",
            "status": "fail" if any(i.get("code", "").endswith("_MISSING") and i.get("severity") == "error" for i in issues) else "pass",
            "detail": "文件存在性检查",
        },
    )
    return out


def analyze_network(
    root: str | Path,
    *,
    profile: Mapping[str, Any] | None = None,
    note: str = "",
) -> Dict[str, Any]:
    """Scan a network dataset directory and return a JSON-safe report payload."""
    root = Path(root)
    dataset_profile = load_network_profile(profile) if profile is not None and not isinstance(profile, Mapping) else (
        copy.deepcopy(dict(profile)) if isinstance(profile, Mapping) else default_network_profile()
    )
    files = discover_network_files(root)
    issues: List[Dict[str, Any]] = []
    for label, filename, expected_key in [
        ("节点表", "nodes", "expected_node_count"),
        ("原始边表", "raw_edges", "expected_raw_edge_count"),
    ]:
        if files[filename] is None:
            _issue(
                issues,
                "error",
                f"{filename.upper()}_MISSING",
                f"找不到{label}文件（约定：*{ 'node' if filename == 'nodes' else 'raw' }*.txt/.edges）",
                file=str(root),
                recommendation="确认数据集目录结构，或用 profile/README 中的文件约定准备输入。",
            )
    if files["layers"] is None and dataset_profile.get("expected_aggregated_layer_count"):
        _issue(issues, "error", "LAYERS_MISSING", "数据 profile 要求聚合层清单，但找不到 *layer*.txt", file=str(root))
    if files["multiplex"] is None and dataset_profile.get("expected_multiplex_edge_count"):
        _issue(issues, "error", "MUX_MISSING", "数据 profile 要求多重网络边表，但找不到 *multiplex*.edges", file=str(root))
    if files["summary"] is None and dataset_profile.get("expected_disruption_count"):
        _issue(issues, "error", "DISR_SUMMARY_MISSING", "数据 profile 要求中断摘要，但找不到 *disruptions*summary*.txt", file=str(root))
    if files["disruptions_dir"] is None and dataset_profile.get("expected_disruption_count"):
        _issue(issues, "error", "DISR_DIR_MISSING", "数据 profile 要求 Disruptions 目录，但找不到", file=str(root))

    node_ids: set[int] = set()
    node_labels: set[str] = set()
    node_stats: Dict[str, Any] = {"file": files["nodes"].name if files["nodes"] else ""}
    if files["nodes"] is not None:
        node_ids, node_labels, node_stats = _parse_nodes(files["nodes"], issues, dataset_profile)

    layer_ids: set[int] = set()
    layer_stats: Dict[str, Any] = {"file": files["layers"].name if files["layers"] else ""}
    if files["layers"] is not None:
        layer_ids, _rows, layer_stats = _parse_layers(files["layers"], issues, dataset_profile)

    raw_stats: Dict[str, Any] = {"file": files["raw_edges"].name if files["raw_edges"] else ""}
    raw_lines: set[str] = set()
    if files["raw_edges"] is not None:
        raw_stats = _parse_raw_edges(files["raw_edges"], issues, dataset_profile, node_labels)
        raw_lines = set(raw_stats.get("line_counts", {}))
    if node_labels and raw_stats.get("parsed_rows") is not None:
        isolated = node_labels - set()
        # Re-run coverage cheaply from raw stats: parse function has no node set
        # output, so check via line_counts is not enough; keep this as a
        # placeholder unless raw stats exposes it.
        # (The parse function records nodes_covered; unknown sets are reported.)
        # A full coverage check is added by comparing counts and a small re-scan.
        covered = _covered_raw_nodes(files["raw_edges"]) if files["raw_edges"] is not None else set()
        isolated = node_labels - covered
        if isolated:
            _issue(
                issues,
                "warning",
                "NODE_ISOLATED",
                "节点表中有 {len(isolated)} 个站点不在原始边表：".format(len(isolated)) + _examples(sorted(isolated)),
                file=files["nodes"].name if files["nodes"] else "",
                recommendation="确认这些站点是否已停用；若它们是有效站点，原始边表可能漏线。",
            )
    mux_stats: Dict[str, Any] = {"file": files["multiplex"].name if files["multiplex"] else ""}
    if files["multiplex"] is not None:
        mux_stats = _parse_multiplex(files["multiplex"], issues, dataset_profile, node_ids, layer_ids)
    summary_ids: Dict[str, str] = {}
    summary_stats: Dict[str, Any] = {"file": files["summary"].name if files["summary"] else ""}
    if files["summary"] is not None:
        summary_ids, summary_stats = _parse_disruption_summary(
            files["summary"], issues, dataset_profile, node_labels, raw_lines
        )
    dir_stats: Dict[str, Any] = {"dir": files["disruptions_dir"].name if files["disruptions_dir"] else ""}
    if files["disruptions_dir"] is not None:
        dir_stats = _parse_disruption_files(
            files["disruptions_dir"], issues, summary_ids, node_ids, layer_ids, dataset_profile
        )

    error_count = sum(1 for item in issues if item["severity"] == "error")
    warning_count = sum(1 for item in issues if item["severity"] == "warning")
    info_count = sum(1 for item in issues if item["severity"] == "info")
    score = max(0.0, 100.0 - 8 * error_count - 2 * warning_count)
    summary = {
        "nodes": int(node_stats.get("rows", 0)),
        "raw_edges": int(raw_stats.get("parsed_rows", 0)),
        "raw_lines": int(raw_stats.get("unique_lines", 0)),
        "aggregated_layers": int(layer_stats.get("rows", 0)),
        "multiplex_edges": int(mux_stats.get("rows", 0)),
        "disruptions": int(summary_stats.get("rows", 0)),
        "disruption_files": int(dir_stats.get("matched_files", 0)),
        "disruption_edges": int(dir_stats.get("total_edges", 0)),
        "quality_score": round(score, 1),
        "issue_counts": {"error": error_count, "warning": warning_count, "info": info_count},
        "missing_files": [
            key
            for key in ("nodes", "raw_edges", "layers", "multiplex", "summary", "disruptions_dir")
            if files.get(key) is None
        ],
    }
    checks = _checks(issues, summary)
    summary["checks"] = {
        "pass": sum(1 for check in checks if check["status"] == "pass"),
        "warn": sum(1 for check in checks if check["status"] == "warn"),
        "fail": sum(1 for check in checks if check["status"] == "fail"),
    }
    rendered_files = {
        key: (str(value) if value is not None else None)
        for key, value in files.items()
        if key != "root"
    }
    hashes = {
        stats.get("file"): stats.get("sha256")
        for stats in (node_stats, layer_stats, raw_stats, mux_stats, summary_stats)
        if stats.get("file") and stats.get("sha256")
    }
    return {
        "meta": {
            "version": VERSION,
            "generated_at": _iso_now(),
            "mode": "network",
            "llm": {"engine": "offline-template", "mode": "offline", "model": None},
        },
        "dataset": {"name": root.name, "path": str(root), "note": note},
        "network_profile": {
            "name": dataset_profile.get("name"),
            "version": dataset_profile.get("version"),
            "description": dataset_profile.get("description"),
        },
        "files": rendered_files,
        "source_hashes": hashes,
        "summary": summary,
        "nodes": node_stats,
        "layers": layer_stats,
        "raw_edges": raw_stats,
        "multiplex": mux_stats,
        "disruptions": {"summary": summary_stats, "files": dir_stats},
        "checks": checks,
        "issues": issues,
    }


def _covered_raw_nodes(path: Path) -> set[str]:
    covered: set[str] = set()
    try:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            parts = line.split()
            if len(parts) == 3:
                covered.update(parts[1:3])
    except (OSError, UnicodeDecodeError):
        pass
    return covered
