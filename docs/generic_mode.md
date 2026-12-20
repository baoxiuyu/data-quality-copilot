# 通用 CSV 模式（Generic profiling）

> 先回答“这张表长什么样、哪里可疑”，再决定要不要清洗、怎么清洗。

## 什么时候使用

运行 `python -m data_quality_copilot -i <file>` 时，默认 `--mode auto`：

1. 输入列里包含全部 14 个运单必需字段 → 运单规则包（`cleaning.py` + `quality.py` + `business.py` + `narrative.py`）。
2. 否则，可识别的运单字段 ≥5 个且至少包含一个核心字段 → partial 部分运单模式（`partial.py`，见 `docs/partial_mode.md`）。
3. 否则 → 通用模式（本文件），对任意列名、任意列数的 CSV 做结构体检。

也可以显式指定：

- `--mode generic`：强制通用体检，即使表里刚好有运单字段。
- `--mode shipment`：强制运单模式；缺少必填列会报错，避免悄悄用错规则。
- `--mode partial`：强制部分运单模式；至少 5 个可识别字段且含核心字段。

## CLI

```bash
cd out/data-quality-copilot
PYTHONPATH=src python -m data_quality_copilot \
  -i data/your.csv -o reports/your_csv
```

常用参数：

| 参数 | 默认 | 说明 |
|---|---|---|
| `--mode` | `auto` | `auto` / `shipment` / `partial` / `generic` |
| `--encoding` | `auto` | 依次尝试 UTF-8-SIG / UTF-8 / GB18030 / Big5 / Latin-1；也可显式指定 |
| `--delimiter` | `auto` | 自动检测 `,`、`;`、Tab、`|`；`whitespace` 按连续空白；也可显式指定 |
| `--no-header` | 关 | 无表头输入，列名生成 `col_1...` |
| `--sheet` | 第一个 | Excel 工作表名或 0 起的序号（仅 `.xlsx`/`.xlsm`） |
| `--column-map` | 无 | JSON 字段映射，仅作用于 shipment/partial；不能与 `--mode generic` 同用 |
| `--fail-under` | 无 | 质量分低于阈值时仍写报告，但 CLI 退出码为 3 |
| `--dataset-note` | 空 | 写入报告的数据来源说明，适用于四种模式（含 network） |

## 输入格式

- CSV/TSV/文本：自动识别编码（UTF-8-SIG、UTF-8、GB18030、Big5、Latin-1）和分隔符（`,`、`;`、Tab、`|`），可显式覆盖。
- 空白分隔：`--delimiter whitespace`（别名 `space`）按连续空白切分，适合表格软件复制出的文本。
- 无表头：`--no-header`，列名变为 `col_1...`，适合用来检查原始导出文件的结构。
- Excel：`.xlsx` / `.xlsm`，`--sheet` 可为 0 起的序号或工作表名；读取缓存值，不重算公式。`.xls` 旧格式不支持。
- `--column-map <json>` 可给运单/partial 提供显式列名映射；`--mode generic` 与它互斥，auto 落入 generic 时映射不参与通用体检。

## 检查什么

### 1. 表级概览

- 行数、列数、单元格数；
- 缺失单元格数/占比，完全无缺失的行数，含缺失的行数，全空行数；
- 去空白后的完全重复行数；
- 类型分布：数值 / 日期 / 文本 / 全空；
- 启发式“数据卫生分”（定义见下）。

### 2. 列级体检

每一列都会得到：

| 字段 | 含义 |
|---|---|
| `inferred_type` | `numeric` / `date` / `text` / `empty` |
| `non_missing` / `missing` / `missing_pct` | 非空数、缺失数、缺失率 |
| `unique` / `unique_pct` | 非空不同取值数与比例 |
| `type_valid_pct` | 数值/日期列的可解析比例；文本列为 `null` |
| `top_values` | 仅文本列且不同取值 ≤20 时给出前 5 个值及计数 |
| `flags` | `empty` / `mostly_missing` / `has_missing` / `constant` / `invalid_numeric` / `invalid_date` / `all_unique` / `high_cardinality` |
| `invalid_examples` | 数值/日期列中最多 3 个解析失败示例（截断到 120 字符） |

### 3. 数值列

用与运单模式相同的 `parse_numeric` 解析：支持 `$`、`£`、`€`、`¥`、千分位、`kg` 等单位、括号负数、Unicode 负号。只有非空值中至少 80% 可解析，才推断为数值列。

给出可解析/不可解析数量、Min、P25、中位、均值、P75、Max、负值数、零值数、1.5×IQR 离群点数。离群点是分布信号，不是错误。

### 4. 日期列

只有非空值中至少 80% 可解析为日期，且带有年份/日期线索时才推断为日期列。使用 `pandas.to_datetime(..., errors="coerce", format="mixed")`；解析失败的示例会被保留。

给出可解析/不可解析数量、最早/最晚日期与跨度天数。**日月顺序歧义、时区、业务日期边界需要人工确认。**

### 5. 问题清单

每条问题包含：`severity`（high/medium/low/info）、`column`、`title`、`detail`、`recommendation`。目前覆盖：

- 全空行、无数据行、完全重复行；
- 整列为空、缺失率 ≥50%、缺失率 ≥20%；
- 常量列；
- 数值列中的非数值内容；
- 日期列中无法解析的值；
- 文本列“每行都不同/高基数”，提醒可能是 ID 或自由文本。

## 通用模式“清洗”做了什么

`clean_generic_frame` **只做两件事**：

1. 去掉每个单元首尾空白（列名也去首尾空白；重复列名会追加 `_2`、`_3`）；
2. 删除去空白后完全相同的重复行（保留第一次出现）。

它不会：

- 把 `$1,200` 强转成数值（`cleaned_generic.csv` 仍保留原文本）；
- 把缺失填 0 或“未知”；
- 按业务主键去重（它不知道你的业务主键是什么）；
- 推断跨表关系或行业口径。

`generic_cleaning_log.json` 会记录实际执行和没有执行的操作。

## “数据卫生分”定义

这是一个**结构启发式**，不是业务质量评分：

```
完整性 completeness = 1 - 缺失单元格 / 总单元格
唯一性 uniqueness   = 1 - 完全重复行 / 总行数
可解析率 validity   = 数值/日期列 type_valid_pct 的平均（没有这类列时为 None）

若存在数值/日期列：
    score = 100 × (0.50 × completeness + 0.20 × uniqueness + 0.30 × validity)
否则：
    score = 100 × (0.70 × completeness + 0.30 × uniqueness)
```

边界：没有数据行时分数为 0。权重是透明的演示口径，欢迎替换为自己的治理标准。

## 真实数据示例（SCMS）

SCMS Direct Drop 子集的 18 列是运单字段，因此默认会走运单规则包；强制 `--mode generic` 可以看到同一数据作为“任意 CSV”的结构体检结果：

```bash
PYTHONPATH=src python -m data_quality_copilot \
  -i data/scms_direct_drop_mapped.csv -o reports/scms_generic --mode generic \
  --dataset-note "公开真实数据演示：USAID SCMS Direct Drop 子集（通用模式，任意列体检）"
```

结果：4,920 行 × 18 列，缺失单元格 19.3%，无完全重复行；识别出 3 个整列为空（priority / delay_reason / on_time_flag）、order_date 缺失 20.8%、origin_country 缺失 20.7%、status 只有一个非空取值；数据卫生分 90.3；检出 3 个 high、3 个 medium 问题。

## 输出文件

| 文件 | 说明 |
|---|---|
| `generic_profile.json` | 完整结构化结果（summary / columns / issues / dataset / meta） |
| `generic_cleaning_log.json` | 通用模式实际执行的安全清洗动作 |
| `cleaned_generic.csv` | 去首尾空白 + 去完全重复行后的副本 |
| `report_zh.html` | 自包含 HTML 报告 |
| `report_zh.md` | Markdown 版本 |

## 隐私与边界

- 通用报告会包含列名、低基数文本列的取值计数和异常值示例；**分享前请按组织数据分级做脱敏与授权检查**。
- 报告是本地生成的，不含外链资源；通用模式不调用 LLM。
- 类型推断是启发式，不会修改 `generic_profile.json` 之外的原始数据；只有 `cleaned_generic.csv` 会写入裁剪空白后的副本。
- 如果数据需要业务规则（准时率、单位、客户/供应商口径等），请使用已有 schema 的运单模式，或为你的领域新增 schema/规则包。
