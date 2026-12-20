# 用大白话讲清楚这个项目

## 先把项目当成一家公司里的“数据质检站”

想象一条流水线每天收到一张运单表，可能来自 Excel、系统导出、合作方邮件。表里有：

- 日期写成 `2025/03/01`、`01-03-2025` 甚至空的；
- 国家写成 `US`、`United States`、`美国`；
- 供应商名字有好几种拼法；
- 同一票运单重复出现，甚至两条内容还打架；
- 有些列干脆没有，比如“运费”那一列不存在。

如果直接拿这张表算准时率、做地图、发给老板，结果看起来像真的，其实可能是错的。这个项目就是这条流水线旁边的**数据质检站**：

1. **先体检**：这张表有几行几列、哪些列空得多、哪些列重复、日期/数字能不能读；
2. **再清洗分拣**：能确定修的就修（日期格式、供应商别名、重复单号），不能确定的放进“人工复核”箱子；
3. **再算分**：质量分是多少、哪里扣分；
4. **再出报告**：给出中文 HTML/Markdown，里面有数字、有图表、有结论；
5. **最后验收**：业务方写一个契约（例如“质量分≥90、隔离率≤25%”），不达标就亮红灯；
6. **定时跑、出问题告警**：`scheduled_check.py` 可以挂到 cron/任务计划程序上。

一句话：**它不是另一个画图工具，而是尽量让“分析用之前的数据”可信、可复核。**

## 一步一步拆开看

### 第 1 步：先把文件读进来

支持 CSV、TSV、空白分隔文本、Excel（`.xlsx`/`.xlsm`，可以指定工作表）和无表头文件。CSV 会尝试常见编码和分隔符；读不了就明确报错，不瞎猜。

### 第 2 步：决定这张表走哪条路（`auto` 模式）

- **14 个运单字段齐全** → `shipment`（完整运单规则包）；有一个“promised date → actual delivery”这样的标准字段体系。
- **缺字段，但≥5 个可识别字段且至少有一个核心字段** → `partial`（部分运单模式）。不补造缺失列，只对现有字段做能做的检查。
- **其他表**（比如零售订单、调查表）→ `generic`（通用体检）。只做结构体检和安全清洗，不假装懂业务。

也可以手动强制其中一种模式。字段名不对时，可以用内置别名（Order Date、Supplier、运单号、供应商等）自动识别，或传 `--column-map mapping.json` 明确告诉它“哪列对应哪个标准字段”。

### 第 3 步：体检

通用体检会回答：

- 有多少缺失单元格；是否有整列为空；
- 是否有完全重复的行；
- 每列像数字、日期、文本还是全空；能解析多少；
- 数值列的最小/中位/最大、是否有离群点；日期最早最晚；
- 文本列的高频取值；
- 问题清单：哪一列、证据是什么、建议怎么处理。

这里有个重要的克制：**通用模式不会自动改你的业务数据**。它只做“去首尾空格、去完全重复行”这种安全动作，不做数值强转、不补空值、不猜主键。

### 第 4 步：运单清洗：修得动的修，修不动的隔离

对运单规则包：

- 统一日期格式、金额、状态、国家、供应商别名；
- 按运单号去重；同一单号内容冲突的不能随便留一条；
- 缺少关键字段、日期无法解析、状态与交付日期矛盾等记录 → 进隔离表，并写明原因。

**隔离 ≠ 删除。** 隔离表保留了原始行和原因，人可以复核。因为错误丢掉数据比错误清洗更难发现。

### 第 5 步：算质量分

完整运单模式只看 14 个必填业务字段，四个维度：

| 维度 | 权重 | 白话解释 |
|---|---:|---|
| 完整性 | 35% | 必填字段是不是都有值 |
| 有效性 | 25% | 日期、数字能不能读，值是否在合法范围 |
| 唯一性 | 20% | 运单号有没有重复 |
| 一致性 | 20% | 日期先后、状态和交付日期、准时标记和实际交付是否吻合 |

100 分不代表“数据没问题”，只代表“按这套定义检查没发现问题”。这句话在面试里很重要，别把分数说成绝对真理。

部分模式（partial）没有 18 列时：只评估当前有的字段；如果“一致性”没有适用检查，就不把这一项硬算进去，其余维度按权重重新归一化；依赖缺失列的业务指标标为“不可评估”。

通用体检的“数据卫生分”是另一套**结构启发式**（完整性 50% + 唯一性 20% + 类型可解析率 30%），跟运单业务质量分不是一回事。

### 第 6 步：业务分析和报告

只对“分析就绪”的那批行计算：

- 准时率、平均运输周期；
- 月度趋势、供应商对比、延误原因；
- 部分模式下，缺字段的指标明确显示“不可评估”。

报告有两种叙述引擎：

- **离线模板**：不需要任何 API Key，整个项目离线也能跑；
- **LLM 叙述**：把聚合后的指标交给模型写成中文摘要，但**不进原始明细、不让模型改数或改规则**；返回 JSON 会做结构校验，失败就回退到模板。

一句话原则：**规则和数字是代码算的，LLM 只负责“把已经算好的东西说人话”。**

### 第 7 步：数据契约和红灯

清洗规则是代码，验收标准是业务决定。所以项目把验收门放在 JSON 契约里，例如：

```json
{
  "name": "shipment-delivery-standard",
  "version": "1.0",
  "default_mode": "auto",
  "partial": {"min_fields": 5, "require_core_fields": true},
  "gates": {
    "min_clean_quality": 90,
    "max_quarantine_rate": 0.25,
    "min_clean_rows": 1,
    "min_generic_hygiene": 80
  }
}
```

运行 `--contract contracts/shipment_contract.json` 后，每条门都会打印实际值和通过/失败；不通过时进程退出码为 3，但报告、清洗结果和隔离表照样写出——**先保留证据，再亮红灯**。报告顶部也会显示验收结果。

### 第 8 步：定时运行和告警

`scripts/scheduled_check.py` 给调度器用：

- 每次跑在 `runs/` 下建带时间戳的目录；
- 结果写进 `scheduled_runs.jsonl`；
- 失败时向 Webhook 发一条小 JSON；
- 退出码能区分通过、运行错误、门禁失败、通知失败、超时。

它不是“内置的监控平台”，只是把项目接到了 cron / Windows 任务计划程序 / CI 上。

## 一个 10 行小例子

`data/demo_hand_shipments.csv` 是一份故意放了问题的合成运单表（10 行），适合对着报告一步步看：

| 原始情况 | 处理结果 |
|---|---|
| `SHIP-1001` 出现两次，交付日期分别是 2025-02-09 和 2025-02-11 | 同运单号内容冲突，保留一条，另一条按冲突重复移除 |
| `SHIP-1002` 出现两次，两行完全一样（只是 `delivered` 小写、供应商写 `Pacific Link`） | 规范化后完全重复，去掉 1 行；保留行统一为 `Delivered` / `Pacific Link Logistics` |
| `SHIP-1003` 状态是 `Delivered`，但没有交付日期 | 进入隔离表：`delivered_missing_delivery_date` |
| `SHIP-1004` 状态是 `in transit`，却有交付日期 | 进入隔离表：`non_delivered_with_delivery_date` |
| `SHIP-1005` 重量填 `Weight Captured Separately` | 进入隔离表：重量不是数字，不猜成 0 |
| `SHIP-1006` 下单日期写 `not-a-date` | 进入隔离表：`invalid_date:order_date` |
| `SHIP-1007`、`SHIP-1008`、`SHIP-1001`、`SHIP-1002` 的保留行 | 清洗后进入分析就绪集 |

跑完后：10 行原始 → **4 行分析就绪，4 行隔离，2 行重复记录被移除**；质量分 85.0 → 100.0。归一化时还修正了 3 个状态、8 个供应商名、5 个目的国家/地区和 1 个优先级写法。

质量分虽然变成 100.0，**验收契约仍然 FAIL**：隔离率是 4/10 = 40%，超过契约要求的 25%。这正好说明：

- “剩下的 4 行全过规则”不等于“整批 10 行可以交付”；
- 门禁失败不是工具坏了，而是它在提醒你：这批数据有 40% 需要人工复核。

复现命令：

```bash
PYTHONPATH=src python -m data_quality_copilot \
  -i data/demo_hand_shipments.csv -o reports/demo_hand \
  --mode shipment --contract contracts/shipment_contract.json --llm offline
```

报告在 [reports/demo_hand/report_zh.html](../reports/demo_hand/report_zh.html)，截图在 [demo_hand_preview.jpg](demo_hand_preview.jpg)。

## 拿得出手的结果

- 合成运单样例：740 行 → **617 行分析就绪，103 行隔离**；质量分 96.1 → 100.0；交付 484 票，平均准时率 77.7%。
- 真实公开数据（USAID SCMS 直发子集）：4,920 行 → **1,809 行就绪，3,111 行隔离**；质量分 84.5 → 100.0；准时率 93.2%。
- 部分字段演示：740 行、只有 8 个可识别字段 → **677 行就绪，43 行隔离**；质量分 96.8 → 98.8；依赖缺失字段的指标明确标为不可评估。
- 真实网络数据（London Multiplex Transport）：369 节点、503 条原始线路边、441 条多重边、325 个中断场景、140,481 条中断边 → **0 error、1 warning、质量分 98.0**；`network-release-standard` 契约 PASS。
- 真实非交通图数据（SNAP email-Eu-core）：1,005 节点、25,571 条有向边、642 条允许的自环 → **0 error、0 warning、质量分 100.0**；`network-release-standard` 契约 PASS。
- 自动化：当前 **67 个测试通过**，覆盖读取、映射、partial、契约、网络/通用图、CLI 和调度器。

## 面试时的 30 秒版本

> 我做了一个 Python 数据质量工具，解决“表拿来做分析之前不知道能不能信”的问题。它先自动体检任意 CSV；如果识别到运单字段，就按一套显式规则清洗、把不能可靠修复的记录隔离、按四个维度算质量分并生成中文报告；缺字段时会降级为部分字段模式，明确标注哪些指标不可计算；如果输入是一个网络数据目录，就按 profile 校验节点、边、关系层、期望数量和文件之间的引用一致性——既支持 London 多层交通网络，也支持普通节点表+边表。为了不让它只是一个演示，我加了 JSON 数据契约做质量门、退出码和定时运行/Webhook 告警。LLM 只负责把聚合指标写成叙述，清洗、计算和验收都是确定性的。测试 67 个，并用合成数据、公开真实数据、伦敦多层交通网络和一份公开邮件网络数据做过验证。

## 可能被追问的问题

**“为什么不直接让大模型清洗和判断？”**
因为这类结果要可解释、可复现、可审计。模型可能把“Freight Included in Commodity Cost”猜成 0，也可能悄悄丢掉一行。这里清洗、评分、门禁全是确定性代码；模型只做叙述。

**“质量分 100 就说明数据很好吗？”**
不是。它只说明按这套 14 字段检查规则没有发现问题；不覆盖业务含义、抽样偏差、未观察到的错误。真实数据要到 100 分通常是因为有问题的行被隔离了，剩下的“就绪集”满足规则，这不是“全量数据完美”。

**“那 3,111 行隔离是不是工具太严格了？”**
真实数据里 1,900 行运费写的是“运费含在货值中”、1,927 行重量写的是“重量另行记录”等业务文本，工具不能把它们猜成 0，所以保留为人工复核。隔离率本身就是要给业务看的信号。

**“为什么通用模式不补空值？”**
因为不知道业务含义时，补值就是编数据。通用模式只描述问题，不替用户定规则；要进入业务规则，就为那个领域写 schema/规则包。

**“没有 Power BI 吗？”**
这个项目不是 BI 看板，是数据治理/质量工程的小工具。报告是用 HTML/SVG 生成的，能独立打开；Power BI 是另一个能力项，不要把它和这个项目的重点混在一起。

**“这能叫数据契约吗？”**
这是轻量级批次验收契约：质量阈值、隔离率、就绪行数和默认模式；不是完整的跨系统数据契约平台（没有 schema 版本协商、数据血缘、SLA 管理）。我在文档里也明确写了边界。

**“网络数据为什么不能用通用 CSV 体检？”**
因为 CSV 体检只能看单表的缺失、重复和类型；但网络数据的关键风险是跨表引用：一条边引用了不存在的节点、某个中断摘要没有对应的 `.edges` 文件、325 个文件里有漏掉的编号——这些问题单看一张表发现不了。`network` 模式的 London 布局和通用图布局，都是把这类图数据约束显式地做成检查和契约。

## 自己重跑一遍

```bash
cd out/data-quality-copilot
python -m pip install -r requirements.txt
PYTHONPATH=src python -m unittest discover -s tests

# 完整运单样例 + 契约
PYTHONPATH=src python -m data_quality_copilot \
  -i data/shipments_raw.csv -o reports/sample --llm offline \
  --contract contracts/shipment_contract.json

# 部分字段模式
PYTHONPATH=src python -m data_quality_copilot \
  -i data/shipments_partial_demo.csv -o reports/sample_partial --mode partial \
  --contract contracts/shipment_contract.json

# 网络数据模式（输入是目录）
PYTHONPATH=src python -m data_quality_copilot \
  -i "path/to/London_Multiplex_Transport/Dataset" \
  -o reports/london_network --mode network \
  --network-profile configs/london_network_profile.json \
  --contract contracts/network_contract.json

# 通用图模式：任意节点表 + 边表（示例为 SNAP email-Eu-core）
PYTHONPATH=src python -m data_quality_copilot \
  -i data/external/email_eu_core -o reports/email_eu_core --mode network \
  --network-profile configs/email_eu_core_graph_profile.json \
  --contract contracts/network_contract.json

# 定时运行示例（没有 Webhook 也能跑）
python scripts/scheduled_check.py \
  --input data/shipments_raw.csv \
  --contract contracts/shipment_contract.json \
  --runs-dir runs --label daily-shipments
```

打开 `reports/sample/report_zh.html` 就能看到带质量门结果的中文报告。规则细节见 [README](../README.md)、[partial_mode.md](partial_mode.md)、[network_mode.md](network_mode.md)、[graph_mode.md](graph_mode.md)、[contracts.md](contracts.md)、[scheduling.md](scheduling.md)。
