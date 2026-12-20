# email-Eu-core（SNAP）数据来源

本目录的非交通网络示例来自 Stanford SNAP 的 **email-Eu-core network**，用于演示通用图数据校验器。

- 数据集页面：<https://snap.stanford.edu/data/email-Eu-core.html>
- 下载文件：
  - `email-Eu-core.txt.gz` → `email-Eu-core.txt`（sha256 `52583871255368570372333457e854951e7e85f30cab4aa1afc5f5ce3cc1d2f8`）
  - `email-Eu-core-department-labels.txt.gz` → `email-Eu-core-department-labels.txt`（sha256 `015c8cee3eb7d15a03d1c5ceed87a9dc0964c978c16db01542e5ff8b93741c6d`）

## 数据含义

- 节点：1,005 名研究机构成员（已匿名化）。
- 边：25,571 条有向邮件关系；`u → v` 表示 u 至少给 v 发过一封邮件（只包含机构内部成员之间）。
- 部门标签：42 个部门（0–41），每个人恰好属于一个部门。
- 数据允许自环：共有 642 条 `u → u` 的邮件关系；它们在原始数据中有明确语义，不是格式错误。
- 没有完全重复的有向边，也没有节点 ID 未知的边。

## 引用

- Hao Yin, Austin R. Benson, Jure Leskovec, and David F. Gleich. "Local Higher-order Graph Clustering." KDD 2017.
- J. Leskovec, J. Kleinberg and C. Faloutsos. "Graph Evolution: Densification and Shrinking Diameters." ACM TKDD, 1(1), 2007.

数据版权归原作者/Stanford SNAP 所有。本项目仅作非商业研究与教学演示；公开再分发前请核对 SNAP 页面及原作者的条款，并保留引用与来源链接。

## 校验收到的结论

使用 `configs/email_eu_core_graph_profile.json` 运行后的结果：

- 1,005 nodes / 25,571 edges / 1 edge table / 42 unique labels。
- 642 个自环（profile 已设置 `allow_self_loops: true`；报告为 info 提示，不扣分）。
- 0 个重复有向边、0 个未知端点、0 个孤立节点、0 error / 0 warning。
- 图数据质量分 100.0，`network-release-standard` 契约 PASS。

> ⚠️ 注意：这份数据里 `directed: true`。如果你把同一份数据按无向图处理，`1 2` 与 `2 1` 会被视为重复边，报告会给出错误；这不是数据坏了，而是 profile 方向声明错了。
