# 多层交通网络模式（network）

`generic` 模式看的是“一张表有没有空值、重复、类型问题”；但一张网络数据集的好坏，很大程度取决于**表与表之间是否对得上**：边上的站点是否都在节点表里、每条线路是否都在边表里出现、325 个中断摘要是否都有对应的 `.edges` 文件。`network` 模式就是把这个校验过程显式化、可复现。

> 这篇文档描述的是 London Multiplex Transport（De Domenico et al.）布局的**领域规则包**。如果你的数据只是普通的节点表 + 边表（例如邮件网络、关注关系、交易关系），请使用 profiles 中 `layout: table-graph` 的**通用图模式**，见 [graph_mode.md](graph_mode.md)；同一个 `--mode network` 入口会根据 profile 的 `layout` 分派。

## 输入布局

`--mode network` 或 `auto` 下传入一个**目录**（而不是 CSV 文件）。目录里应包含：

```text
Dataset/
├─ london_transport_nodes.txt       节点表：nodeID nodeLabel nodeLat nodeLong
├─ london_transport_layers.txt      聚合层表：layerID layerLabel
├─ london_transport_raw.edges       原始线路边：line stationA stationB（无表头）
├─ london_transport_multiplex.edges 多重网络：layer nodeA nodeB weight（无表头）
├─ london_transport_disruptions_summary.txt  中断摘要（无扩展名要求）
└─ Disruptions/
   └─ <...>_DISR<...>.edges         每个中断场景的边表（无表头）
```

文件按文件名模式发现（含 `nodes`、`layers`、`raw` 且后缀 `.edges`、`multiplex`、`disruptions` 且后缀 `.txt`）；中断边文件必须放在 `Disruptions/` 目录里。文件名不符合约定会形成 issue，而不是让程序崩溃。

当前使用的真实数据在：

```text
path/to/London_Multiplex_Transport/Dataset
```

## 它检查什么

检查分成 8 个组；每条 issue 都带 `severity`（error / warning / info）、`code`、文件、行号、样例与建议。

| 检查组 | 典型问题 |
|---|---|
| `file_presence` | 缺少节点、层、原始边、多重边、中断摘要或中断目录 |
| `nodes` | 节点 ID 重复、标签为空、坐标缺失/越界、列数不对 |
| `coverage` | 节点没有出现在任何原始边中（`NODE_ISOLATED`，warning） |
| `raw` | 行字段数不对、线路未在层表声明、站点不在节点表、重复边、自环 |
| `layers` | 层 ID/标签重复、层数与 profile 不符 |
| `multiplex` | 边的层或节点未声明、权重不是正整数、重复、自环 |
| `summary` | 中断 ID 重复、层/站点不存在、百分比越界、自环（warning） |
| `disruption_files` | 摘要与文件不一一对应、缺文件/多文件、文件字段数不对、节点/层不存在、自环、重复边 |

**只读**：程序不会修改 `Dataset/` 里任何文件；每份源文件都记录 SHA-256。

## 质量分与契约

- 每个 error 扣 8 分，每个 warning 扣 2 分，从 100 分起扣，最低 0 分。
- 这次真实数据：`369` 节点、`503` 条原始线路边、`13` 条线路、`3` 个聚合层、`441` 条多重网络边、`325` 个中断场景、`325` 个中断文件（共 `140,481` 条中断边）。
- 结果是 **98.0 分、0 error、1 warning**；唯一的 warning 是 `DISR338` 的一条站内中断记录（`district` 线 `wimbledon -> wimbledon` 自环，见中断摘要）。这保留了原表的事实，没有静默丢掉，`network-release-standard` 契约（质量分 ≥ 95 且结构/引用错误 = 0）判定 **PASS**。

契约在 `contracts/network_contract.json`：

```json
{
  "name": "network-release-standard",
  "version": "1.0",
  "default_mode": "auto",
  "gates": {
    "min_network_score": 95,
    "max_network_errors": 0
  }
}
```

数据 profile 在 `configs/london_network_profile.json`，固定期望值（369 节点 / 503 原始边 / 13 条线路 / 3 个聚合层 / 441 条多重边 / 325 个中断）和大伦敦坐标范围。没有传 `--network-profile` 时只做结构校验，不强制这些数量。

> 注意：`min_network_score` / `max_network_errors` 只在 `network` 模式下生效；`min_clean_quality` 等字段只在 shipment/partial 模式生效，`min_generic_hygiene` 只在 generic 生效。契约文件可以同时写多组门槛，CLI 只会应用当前模式的组。

## 运行

```bash
cd out/data-quality-copilot
PYTHONPATH=src python -m data_quality_copilot \
  -i "path/to/London_Multiplex_Transport/Dataset" \
  -o reports/london_network \
  --mode network \
  --network-profile configs/london_network_profile.json \
  --contract contracts/network_contract.json \
  --dataset-note "London Multiplex Transport 原始数据：只读结构校验，不改原文件"
```

`--mode auto` 传入目录会自动进入 network；`--mode network` 传文件会报错而不是退回 generic。`--network-profile` 只能用于 network/auto 目录模式，其他模式使用会直接报错。

### 输出

| 文件 | 内容 |
|---|---|
| `network_profile.json` | 全部结构化事实：summary、nodes/layers/raw/multiplex/disruptions 统计、check 结果、issues、源文件哈希、contract 与 gates |
| `network_issues.csv` | 一行一条 issue：severity、code、文件、行号、样例、建议等 |
| `report_zh.html` | 自包含中文报告（内联 CSS/SVG），首屏是质量分与契约 PASS/FAIL |
| `report_zh.md` | 同内容的 Markdown 版 |

真实数据的报告在 `reports/london_network/report_zh.html`，截图在 `docs/network_report_preview.jpg`。

## 已知边界

- 只支持当前布局和文件名约定；要接入其他网络数据需要写新的 adapter/profile，不会假装通用。
- 多重网络与原始线路边的**权重语义**不同（原始边是无权的线路—站点关系；多重边带正整数权重）；本模式不把两者强加为子集关系。
- 不检查节点的地理拓扑/连通性，也不判断线路本身的业务含义；它保证的是**结构、引用和清单一致性**。
- `Disruptions/` 下的边文件数量多（325 个、共 14 万条边），校验时间主要花在逐文件读取与节点/层引用检查上；仍是本地确定性执行，不需要数据库。
- 质量分公式是项目自定的演示口径，不是行业标准；阈值和期望数量都在 profile / contract 里，改之前请保留变更说明。
- `--network-profile` 与 `--contract` 是两件事：前者管“输入结构期待什么”，后者管“达到什么分数才能放行”。

## 测试

`tests/test_network.py` 覆盖：

- 合成最小网络目录：全部结构检查通过、质量分 100、0 issue；
- 中断摘要中的自环：只产生 1 个 warning、分数 98、报告能渲染该 issue；
- 缺失中断文件 + multiplex 引用未知节点：产生 error，分数低于 100，且 `contract` 可判 FAIL；
- 报告渲染器含 issue/检查内容；
- CLI `--mode network` 端到端：写出 4 个文件、质量 98.0、契约 PASS。

连同后来新增的通用图测试，当前全量 **67 个测试**全部通过。
