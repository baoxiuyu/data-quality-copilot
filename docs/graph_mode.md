# 通用图数据校验模式（profile 驱动的 network）

`network` 模式既能处理 London 多层交通网络，也能处理**任何能写成“节点表 + 边表”的网络数据**。区别不在命令入口，而在传入的 profile：

- profile 里 `layout: table-graph` → 走本页的通用图校验器 `graph.py`。
- profile 里 `layout: london-multiplex` 或没写 layout → 走 London 专用校验器 `network.py`。
- 不传 `--network-profile` → 仍用 London 默认 profile，保持 0.5.0 行为不变。

所以它不是“任意图文件丢进来就能懂”的全自动工具：你仍然要告诉它文件在哪、哪一列是节点 ID、哪两列是边端点、图有没有方向、自环是否允许、期望多少行。这些声明写在 JSON 里，校验逻辑是通用的。

## 快速开始：用 SNAP email-Eu-core 跑一遍

`data/external/email_eu_core/` 里带了 SNAP 的 email-Eu-core 网络（1005 个节点、25571 条有向邮件关系、42 个部门标签）。详细来源和引用见 [data/external/email_eu_core/SOURCE.md](../data/external/email_eu_core/SOURCE.md)。

```bash
cd out/data-quality-copilot
PYTHONPATH=src python -m data_quality_copilot \
  -i data/external/email_eu_core \
  -o reports/email_eu_core \
  --mode network \
  --network-profile configs/email_eu_core_graph_profile.json \
  --contract contracts/network_contract.json \
  --dataset-note "SNAP email-Eu-core public dataset"
```

结果：

| 指标 | 数值 |
|---|---:|
| 节点 | 1,005 |
| 有向边 | 25,571 |
| 部门标签（去重） | 42 |
| 自环 | 642（profile 允许，info 提示，不扣分） |
| 完全重复的有向边 | 0 |
| 未知端点 | 0 |
| 孤立节点 | 0 |
| 图数据质量分 | 100.0 |
| 检查项 | 7 PASS / 0 WARN / 0 FAIL / 3 N/A |
| `network-release-standard` 契约 | PASS（质量分 ≥ 95，错误 = 0） |

报告在 [reports/email_eu_core/report_zh.html](../reports/email_eu_core/report_zh.html)，截图在 [email_eu_core_report_preview.jpg](email_eu_core_report_preview.jpg)。

> 注意方向：email-Eu-core 是有向图。如果 profile 错写成 `"directed": false`，`A→B` 与 `B→A` 会被当成重复边，报告会直接报 `EDGE_DUPLICATE`；这不是数据脏，而是配置错了。

## Profile 怎么写

一个最小 profile：

```json
{
  "layout": "table-graph",
  "name": "my-network",
  "version": "1.0",
  "description": "我的节点-边数据",
  "directed": true,
  "allow_self_loops": false,
  "nodes": {
    "path": "nodes.csv",
    "delimiter": ",",
    "encoding": "auto",
    "no_header": false,
    "id_column": "node_id",
    "label_column": "node_name",
    "latitude_column": null,
    "longitude_column": null
  },
  "edges": [
    {
      "name": "follows",
      "path": "edges.csv",
      "delimiter": ",",
      "encoding": "auto",
      "no_header": false,
      "source_column": "source",
      "target_column": "target",
      "weight_column": null,
      "layer_column": null,
      "allowed_layers": null
    }
  ],
  "expectations": {
    "node_count": 100,
    "edge_count": 300,
    "edge_counts": {"follows": 300}
  }
}
```

- 文件路径相对 `-i` 指向的数据目录，不相对 profile 文件，也不相对当前工作目录。
- `nodes` 可以省略；此时节点集合由边端点派生，无法检查孤立节点和节点表主键。
- `no_header: true` 时必须提供 `columns`（按文件列顺序写逻辑列名）。有表头时不用 `columns`，直接用表头名；若提供了 `columns`，它必须与文件列数一致，会按顺序重命名。
- `delimiter` 支持 `"auto"`、`","`、`";"`、`"tab"`、`"|"`、`"whitespace"`（或 `"space"`）。`"whitespace"` 用于空格/制表符分隔的文本。
- edges 可以有多张表；`name` 必须唯一。`edge_counts` 的键就是这里的 `name`。
- `weight_column`、`layer_column`、`allowed_layers`、`allow_self_loops` 都是可选；`allow_self_loops` 可写在顶层作为默认，也可写在单张 edge 表上覆盖。
- `expectations` 可选。`node_count` 与 `edge_count` 是最常用的一组防漏文件/防重复导入的约束；不写就不检查。
- profile 使用严格校验：未知字段、缺字段、类型错误、自相矛盾的配置（比如只配了 latitude 没配 longitude、`allowed_layers` 却没有 `layer_column`）会直接报错，而不是静默关闭检查。

## 检查项与评分

| 检查 | 内容 | 失败级别 |
|---|---|---|
| `files` | 节点/边文件能读取、列数与配置一致 | error |
| `node_ids` | 节点 ID 非空、唯一；ID 列存在 | error |
| `node_coordinates` | 坐标可解析、在 `latitude_range` / `longitude_range` 内 | error |
| `endpoints` | 边端点非空、在节点表中存在 | error |
| `duplicates` | 有向图按有序端点对；无向图按无序端点对 | error |
| `self_loops` | profile 不允许却出现自环 → error；允许且出现 → info，不扣分 | error / info |
| `weights` | 权重非数字或负数 → error；权重 0 → warning | error / warning |
| `layers` | layer 为空、或不在 `allowed_layers` 中 | error |
| `counts` | 节点数 / 总边数 / 单表行数与 expectations 不一致 | error |
| `coverage` | 节点表里存在没有出现在任何边中的节点 | warning |

质量分：`max(0, 100 - 8 × error - 2 × warning)`；`info` 不影响得分。`checks` 里的 `skip` 表示该检查在 profile 中没有配置（例如没有 weight_column）。

## 输出

`-o` 目录下面生成 4 个文件：

- `graph_profile.json`：完整结构（`meta` / `graph_profile` / `dataset` / `summary` / `nodes` / `edges` / `checks` / `issues` / `files` / `source_hashes` / `contract` / `gates`）。
- `graph_issues.csv`：一行一条 issue（severity、code、文件、行号、实体、消息、建议）。
- `report_zh.html`：自包含中文报告，含验收契约、KPI、检查项表、关系表快照和文件指纹。
- `report_zh.md`：同样内容的 Markdown。

## 边界

- 只做**数据质量与引用完整性**；不计算度、中心性、社区、最短路径，也不验证任何图算法/论文结论。
- 它不是“任意图格式解析器”：不支持 GraphML、GEXF、Neo4j dump、邻接矩阵、边列表以外的 JSON 嵌套等；不会自动检测哪个文件是节点表、哪个是边表。
- 不判断节点/边的**业务语义**是否正确，例如两个节点是不是真的朋友、layer 命名是否符合业务定义；这些需要数据字典或业务确认。
- 对极大图（千万行以上）仍以 pandas 内存读取为主；还没有流式读取。
- `source_hashes` 只用于识别文件是否换过，不是数字签名；期望数量/列映射不匹配时仍可能漏检数据内容变化。
