# 部分运单模式（partial）与输入处理

> 真实业务里，导出的 CSV 常常少字段、列名不一致，甚至没有表头或来自 Excel。
> 这个模式的目标不是“凑齐 18 列再分析”，而是先把**能算的算出来，不能算的明确标出**。

## 1. 什么时候进入 partial

`--mode auto` 的决策顺序：

1. 经过映射后，14 个运单必填字段齐全 → `shipment` 完整规则包；
2. 否则，可识别的标准运单字段 ≥5 个，且至少包含一个核心字段 → `partial`；
3. 否则 → `generic` 通用体检。

核心字段（至少出现一个）：`shipment_id`、`booking_id`、`order_date`、`ship_date`、`customer_id`、`vendor_id`、`vendor_name`、`status`。

也可以显式强制：

- `--mode partial`：若不足 5 个字段或没有核心字段，直接报错（退出码 2），避免把完全无关的表硬当运单；
- `--mode shipment`：仍要求 14 个必填列齐全；
- `--mode generic`：做任意 CSV 结构体检；不能与 `--column-map` 同用。

## 2. 部分模式到底洗了什么、评了什么

只对当前**可用字段**执行确定性规则，不补造不存在的列：

| 环节 | 处理 |
|---|---|
| 解析/规范化 | 日期、数值、国家/供应商别名、状态统一按现有规则处理；不存在的列不处理 |
| 去重 | 有 `shipment_id` 时按运单号识别重复并保留可修复的组内冗余行；没有时唯一性退化为“可用字段整行去重比例” |
| 隔离 | 只按当前可评估的规则隔离：无效日期、已存在字段的缺失、日期顺序矛盾、状态与交付日期矛盾、未知状态/供应商/国家、重复 ID 等；原因写入 `quarantine_reasons` |
| 质量分 | 完整性/有效性/唯一性照常；一致性只纳入有适用检查的维度；某维度无适用字段时从总分中重新归一化权重，不硬按 0 分或满分算 |
| 业务分析 | 只输出可用字段能支撑的指标；缺输入的行级/列级指标在 `business.missing_inputs` 和报告中明确标注“不可评估” |

### 质量分如何重归一化

- 完整性：只用可用字段计算；没有可用字段则为 None；
- 有效性：只统计可用数值/日期/域字段，其他字段不参与分母；
- 唯一性：优先基于 `shipment_id`；没有运单号时使用可用字段组合去重率，并在报告中写明口径；
- 一致性：适用检查（例如日期顺序、状态-日期一致性）一条都不能做时为 None，不计入总分，其余维度按原权重比例归一化。

> 这只是“当前可用字段下的质量分”，不是对缺失字段的评分。缺列本身不会被当作数据质量问题扣分，依赖缺列的业务指标才标为不可评估。

## 3. 字段映射（column map）

### 自动映射

- 先做列名规范化：去掉大小写、首尾/连续空白及常见标点差异后比较；
- 第一轮：标准字段名精确匹配；
- 第二轮：内置中英文别名（如 `Order Date`、`Vendor Name`、`Status`、`运单号`、`供应商` 等）；
- 同一标准字段只接受第一次匹配，避免两列同时映射到同一目标。

内置别名覆盖运单号/订舱号、下单/发运/承诺/交付日期、客户/供应商 ID、供应商名称、始发/目的国家、状态、件数、重量、成本、优先级、延迟原因、准时标记。完整清单见 `src/data_quality_copilot/mapping.py`。

### 显式映射

无法自动识别的列名可以传 JSON：

```json
{
  "Shipment ID": "shipment_id",
  "下单时间": "order_date",
  "发货时间": "ship_date",
  "到货时间": "delivery_date",
  "Supplier": "vendor_name",
  "订单状态": "status",
  "客户编号": "customer_id"
}
```

也接受带包装的格式：

```json
{"mapping": {"Shipment ID": "shipment_id", "..." : "..."}}
```

命令：

```bash
PYTHONPATH=src python -m data_quality_copilot \
  -i data/your_export.xlsx --sheet "运单明细" --no-header \
  --column-map mapping.json -o reports/your_partial
```

校验规则：

- 每个目标字段必须在运单 18 列 schema 内；
- 每个源列必须存在于输入表；
- 不允许两列映射到同一个标准字段；
- 重命名后不允许与已有未映射列同名（产生重复列）；
- 显式文件映射优先于自动别名；如果用了显式映射，未包含的列会保留原名。
- `--column-map` 作用于 `shipment`、`partial`（以及 auto 的分派判断）；`--mode generic` 与 `--column-map` 互斥（CLI 报错）。auto 映射后仍落入 generic 时，映射不参与通用体检。

## 4. 输入格式与读取

| 能力 | 说明 |
|---|---|
| CSV / TSV / 文本 | 编码自动尝试 UTF-8-SIG、UTF-8、GB18030、Big5、Latin-1；`--encoding` 可显式指定 |
| 分隔符 | 自动尝试逗号、分号、Tab、竖线；`--delimiter whitespace`（或 `space`）按连续空白切分；`--delimiter ";"` 等也可显式指定 |
| 无表头 | `--no-header`，列名自动变成 `col_1`、`col_2`…… |
| Excel | `.xlsx` / `.xlsm`，使用 openpyxl（`read_only=True, data_only=True`）；`--sheet 0` 为第一个工作表，或传工作表名；`.xls` 旧格式不支持 |
| 大文件 | XLSX 只读取指定工作表；建议超大的文件优先导出 CSV 再跑 |

> `--sheet` 的序号从 0 开始；默认读取第一个工作表。

## 5. 输出文件

| 文件 | 内容 |
|---|---|
| `report_zh.html` / `report_zh.md` | 报告：字段覆盖、不可评估指标、质量、业务指标、月度/供应商表和规则命中 |
| `partial_quality_report.json` | 质量分（raw/clean）、可用/缺失字段、维度口径、字段映射、业务结果 |
| `cleaned_partial_shipments.csv` | 按可用规则清洗后的分析就绪集 |
| `quarantine_partial_shipments.csv` | 被隔离的记录与原因 |
| `partial_cleaning_log.json` | 实际执行的清洗动作、规则计数、映射 |

## 6. 演示：8 字段、英文别名

```bash
python scripts/prepare_partial_demo.py
PYTHONPATH=src python -m data_quality_copilot \
  -i data/shipments_partial_demo.csv -o reports/sample_partial \
  --dataset-note "合成运单局部演示：仅 8 个字段、英文别名列；用于展示 partial 模式与自动列映射"
```

该演示从合成样例中只保留 8 个字段并改成英文别名：`Shipment ID`、`Order Date`、`Ship Date`、`Promised Date`、`Delivery Date`、`Vendor Name`、`Status`、`Customer ID`。

实测结果：

- 自动进入 `partial`，识别 8/18 个字段（缺 10 个）；
- 740 行 → 677 行分析就绪，43 行隔离；
- 质量分 96.8 → 98.8；
- 可算：准时率 77.2%、平均周期 12.34 天、月度、供应商对比；不可算：总成本、总重量、总件数、延误原因（报告逐项列明缺什么字段）。

## 7. 边界

- partial 不是“完整模式的残缺版”，而是对当前数据边界的诚实报告；它不会把缺失字段补 0，也不会猜供应商/日期。
- 没有 `shipment_id` 又缺少业务主键时，去重只能按整行完全相同处理，不能识别“同一票但字段略有差异”的重复。
- 状态未知值、无法解析的日期/数值在 partial 中会被隔离；这是可复核的处理，不是自动修复。
- 报告分享前仍需按组织数据分级做脱敏和授权检查。
