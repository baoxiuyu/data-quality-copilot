# 通用图数据体检报告

- 生成时间：2026-12-17 15:49（本地时间）
- 输入目录：`email_eu_core` · v0.6.0 · 模式 network · layout table-graph
- 数据来源：SNAP email-Eu-core 公开数据集（非交通网络示例） Schema-driven graph validator：按 profile 对节点/边表做主键、引用、重复、自环、权重、层和数量检查。 数据来源：SNAP email-Eu-core network (https://snap.stanford.edu/data/email-Eu-core.html)；Yin et al. KDD 2017 / Leskovec et al. TKDD 2007。。
- 图方向：有向 · 允许自环：是

> 验收契约：**通过** — network-release-standard v1.0
>
> - **PASS** 网络质量分: 100.00（要求 >= 95.00）
> - **PASS** 结构/引用错误数: 0（要求 <= 0）

## 结论

扫描到 1,005 个节点、25,571 条边（1 个关系表）；节点表 1,005 个唯一 ID；结构/引用检查通过。没有告警。

| 指标 | 数值 |
|---|---:|
| 节点 | 1,005 |
| 边 | 25,571 |
| 关系表 | 1 |
| 重复边 | 0 |
| 自环 | 642 |
| 孤立节点 | 0 |
| 图数据质量分 | 100.0 / 100 |

## 检查项

| 检查 ID | 检查项 | 结果 | 说明 |
|---|---|---|---|
| `files` | 文件读取与 schema | PASS | 所有声明的节点/边表文件均可读取。 |
| `node_ids` | 节点 ID 唯一性与完整性 | PASS | 1,005 个唯一节点 ID，无空值。 |
| `node_coordinates` | 节点坐标（如配置） | N/A | profile 未配置坐标列。 |
| `endpoints` | 边端点非空与引用完整 | PASS | 25,571 条边；端点引用检查通过。 |
| `duplicates` | 重复边 | PASS | 无重复边。 |
| `self_loops` | 自环 | PASS | 允许自环；共 642 条。 |
| `weights` | 权重（如配置） | N/A | profile 未配置权重列。 |
| `layers` | 关系层（如配置） | N/A | profile 未配置关系层。 |
| `counts` | profile 期望数量 | PASS | 节点数/边数与 profile 期望一致。 |
| `coverage` | 孤立节点 | PASS | 所有节点都出现在至少一条边中。 |

## 关系表

| 关系表 | 行数 | 重复边 | 自环 | 未知端点 | 权重范围 | 关系层 |
|---|---:|---:|---:|---:|---|---|
| `email` | 25,571 | 0 | 642 | 0 | — | — |

## 问题清单

| 级别 | 代码 | 位置 | 问题 | 建议 |
|---|---|---|---|---|
| 提示 | `SELF_LOOPS_ALLOWED` | email-Eu-core.txt | 边表 email 有 642 条自环，profile 允许自环（已计入边数，不扣分）。 | 确认自环在业务上是否有意义（例如自己给自己发邮件）；若只是导出异常则修正后重跑。 |

## 文件

- `email-Eu-core-department-labels.txt`（节点表）
- `email-Eu-core.txt`（边表：email）

> 本报告只做数据质量与引用完整性检查，不验证网络模型或论文结论本身。
