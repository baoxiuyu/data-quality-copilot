# 数据字典

> 本字典适用于**运单规则包**。通用 CSV 模式不要求这套 18 列 schema，检查口径见 [generic_mode.md](generic_mode.md)。

## 原始字段（18 列）

| 列 | 类型 | 必填 | 定义与校验 |
|---|---|---:|---|
| `shipment_id` | 文本 | 是 | 运单唯一标识；统一大写/去空格后查重 |
| `booking_id` | 文本 | 是 | 订舱号；统一大写/去空格 |
| `order_date` | 日期 | 是 | 下单日期；支持 ISO、日/月/年、`dd Mon yyyy`、`Mon dd, yyyy` 等 |
| `ship_date` | 日期 | 是 | 发运日期；不得早于 `order_date` |
| `promised_date` | 日期 | 是 | 承诺送达日期；不得早于 `order_date` |
| `delivery_date` | 日期 | 否（条件必填） | 实际送达日期；`Delivered` 时必填，且不得早于 `ship_date`；非交付状态不应填写 |
| `customer_id` | 文本 | 是 | 客户编号（演示中已脱敏） |
| `vendor_id` | 文本 | 是 | 供应商编号；未知 id 进入隔离 |
| `vendor_name` | 文本 | 是 | 供应商名称；按别名表归一化 |
| `origin_country` | 枚举 | 是 | 始发国家/地区；按别名表归一化，未知值隔离 |
| `destination_country` | 枚举 | 是 | 目的国家/地区；同上 |
| `status` | 枚举 | 是 | `Delivered`、`In Transit`、`Pending`、`Cancelled`、`Exception` 等（大小写不敏感） |
| `quantity` | 数值 | 是 | 件数；> 0 |
| `weight_kg` | 数值 | 是 | 重量（kg）；> 0；可带 `kg` 等单位 |
| `cost_usd` | 数值 | 是 | 成本（USD）；≥ 0；可带货币符号/千分位，支持括号负数 |
| `priority` | 枚举 | 否 | 优先级；按别名表归一化 |
| `delay_reason` | 文本 | 否 | 延误原因（如 `Customs`、`Weather`） |
| `on_time_flag` | 布尔文本 | 否 | 原始准时标记；由 `delivery_date <= promised_date` 重新计算，只作对照，不参与质量分 |

## 派生字段

| 列 | 定义 |
|---|---|
| `delay_days` | 已交付且延迟时的 `delivery_date - promised_date` 天数；否则为空 |
| `lead_time_days` | 已交付且可计算时的 `delivery_date - ship_date` 天数 |
| `order_month` | `order_date` 对应的 `YYYY-MM`，用于月度趋势 |

> 准时率的分母是**已交付运单**（`status == Delivered` 且有有效送达日期），不是全部运单。延误天数均值只对“实际延迟 > 0 天”的运单求平均。

## 质量维度

| 维度 | 权重 | 口径 |
|---|---:|---|
| 完整性 | 35% | 14 个必填字段中缺失单元格的反面 |
| 有效性 | 25% | 必填字段中日期/数值不可解析、字段域不合法（如未知国家、非正数量）的反面 |
| 唯一性 | 20% | 以标准化后的 `shipment_id` 计，重复行的反面 |
| 一致性 | 20% | 日期先后、状态与送达日期、准时标记等规则未命中的行占比的反面 |

质量分是 0–100 的加权分。它是演示用口径，不是监管或行业标准。

## 清洗行为

1. 日期、数值、状态、国家、供应商按规则解析和归一化。
2. 完全重复行（去空白后的全部原始列一致）移除。
3. 同一标准化 `shipment_id` 但内容冲突：保留必填非空字段最多的记录；其余进入隔离，保留原因。
4. 任何必填缺失、解析失败、域违规或日期/状态不一致的行进入 `quarantine_shipments.csv`，不进入分析就绪集。
5. 每个隔离行都带 `quarantine_reasons`，可回到原始行人工确认。

## 隔离原因示例

- `missing_required:order_date`
- `invalid_date:ship_date`
- `invalid_numeric:cost_usd`
- `nonpositive:quantity`
- `date_order:delivery_before_ship`
- `delivered_missing_delivery_date`
- `non_delivered_with_delivery_date`
- `unknown_vendor`
- `unknown_country:origin_country`
- `unknown_status`

## 参考数据

国家、供应商、状态、优先级别名表在 `src/data_quality_copilot/reference.py`。这个文件是规则口径的单一来源；实际落地时应改为受版本管理的主数据表，并在报告中记录版本。
