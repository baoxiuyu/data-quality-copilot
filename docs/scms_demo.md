# 真实数据演示：USAID SCMS Delivery History

## 数据来源

- 数据集：**SCMS Delivery History Dataset**（USAID | DELIVER PROJECT，文件日期 2015-09-29）。
- 官方入口：https://www.usaid.gov/opengov/developer/datasets/SCMS_Delivery_History_Dataset_20150929.csv
- 本次实际使用的镜像：https://github.com/aarshg28/Supply-Chain-Analysis/blob/main/SCMS_Delivery_History_Dataset_20150929.csv
- 原始文件保存在 `data/raw/scms_delivery_history_20150929.csv`；未改写源文件，适配只在 `scripts/prepare_scms_demo.py` 中进行。
- 公开发布前请再核对原始数据的使用条款与署名要求；本仓库只把它作为公开数据分析练习。

## 为什么只取 Direct Drop 子集

源数据有 10,324 条发运记录，`Fulfill Via` 分为 `Direct Drop` 与 `From RDC`。  
为了让“下单 → 发运”的时间线在业务上可解释，本演示只取 **Direct Drop** 的 4,920 条。选择规则写在脚本里，而不是在报告中悄悄过滤。

## 字段映射

| 演示字段 | SCMS 来源 | 说明 |
|---|---|---|
| `shipment_id` | `SN` | 原始发运编号；适配时加 `SCMS-` 前缀 |
| `booking_id` | `PO / SO #` | 采购/销售订单编号；同一订单可对应多行 |
| `order_date` | `PQ First Sent to Client Date` | 订单发起日期；`Pre-PQ Process` 等非日期值保持空值 |
| `ship_date` | `PO Sent to Vendor Date` | **代理字段**：源数据没有实际发运日，用采购订单发出日表示发运启动 |
| `promised_date` | `Scheduled Delivery Date` | 原定的交付日期 |
| `delivery_date` | `Delivered to Client Date` | 客户签收日期 |
| `customer_id` | `Country` | 没有客户主数据，使用目的国作为客户维度；报告中明确说明 |
| `vendor_id` | `SCMS-V###` | 按 Manufacturing Site 生成稳定编号 |
| `vendor_name` | `Manufacturing Site` | 供应商/制造地名称 |
| `origin_country` | `Manufacturing Site` 推断 + 站点国家表 | 仅当制造地能明确映射到国家时填写；否则留空并隔离 |
| `destination_country` | `Country` | 目的国 |
| `status` | 固定为 `Delivered` | 只保留有交付日期的记录，所以状态统一为 Delivered |
| `quantity` | `Line Item Quantity` | 数值 |
| `weight_kg` | `Weight (Kilograms)` | 部分值是 “Weight Captured Separately” 等文本 |
| `cost_usd` | `Freight Cost (USD)` | 部分值是 “Freight Included in Commodity Cost” 等文本 |
| `priority` / `delay_reason` / `on_time_flag` | 空 | 源数据没有对应字段；`on_time_flag` 会按送达日期重新计算 |

## 结果

- 直发子集 **4,920** 行 → 分析就绪 **1,809** 行，人工复核队列 **3,111** 行。
- 质量分：**84.5 → 100.0**（合成样例是 96.1 → 100.0）。
- 已交付 1,809 票；平均准时率 **93.2%**；平均运输周期 **127.2 天**。
- 124 票实际延误，平均延误 26.5 天；最弱月份 2010-03（69.4%）；供应商准时率最低 Aurobindo Pharma（83.6%，444 票）。
- 4,920 行中有 1,900 行重量、1,927 行运费不是数值；1,018 行无法从制造地确定始发国。这些行全部进入隔离表并保留原因。

## 诚实边界

1. 这是一个**分析适配层**，不是 SCMS 的原始数据模型：`customer_id` 用国家代替、`ship_date` 用订单发出日代理，`origin_country` 只使用能确认的信息。
2. 所有 `status` 都是 `Delivered`，因此本演示不能观察在途、取消、异常等状态差异；准时率只代表这个直发送达子集。
3. 质量分是本项目的演示口径，不是 USAID 或行业标准；“100 分”只表示剩余行通过了本项目的 14 个必填字段与规则检查。
4. 原始数据里的文本型重量/运费（如 “Freight Included in Commodity Cost”）没有强行转 0；工程上更合理的下一步是业务确认或接主数据，而不是猜值。

## 复现

```bash
python scripts/prepare_scms_demo.py
PYTHONPATH=src python -m data_quality_copilot \
  -i data/scms_direct_drop_mapped.csv -o reports/scms --llm offline \
  --reference data/scms_reference.json \
  --dataset-note "公开真实数据演示：USAID SCMS Delivery History Dataset；仅 Direct Drop 子集；字段由 prepare_scms_demo.py 适配"
```

生成的结果在 `reports/scms/`；可直接打开 `reports/scms/report_zh.html`。
