# 面试讲法（Data Quality Copilot）

## 90 秒版本

> 我做了一个数据质量与报告的小项目，现在有四种入口：一份任意 CSV 先走**通用体检**，看列类型、缺失、重复、分布和问题清单；如果只有部分运单字段，会走 **partial 模式**，只算能算的，缺字段依赖的指标标“不可评估”；如果 14 个运单业务字段齐全，就自动进入**运单规则包**，输出可复核的数据集和中文运营报告；如果输入是网络数据集目录，会走 **network 模式**，按 profile 校验节点、边、关系层、期望数量与文件之间的引用一致性。  
> 项目基于 pandas 和 Python 标准库。清洗和质量判断是确定性的：日期、金额、国家、供应商和状态先做规范化和别名归一，然后按规则去重、隔离无法修复的记录。质量分由四个维度加权：完整性 35%、有效性 25%、唯一性 20%、一致性 20%。  
> 样例里 740 行原始数据清洗出 617 行分析就绪集，103 行进入人工复核；同时算了准时率、平均运输周期、供应商差异和月度趋势。  
> 报告叙述支持离线模板和 OpenAI-compatible LLM：LLM 只拿聚合指标，不拿明细，返回内容会做 JSON 结构校验，出错就退回离线版本。  
> 这个项目的重点不是“让大模型写报告”，而是把数据质量口径、可复算规则和 AI 的边界都放在明面上。

## 3 分钟演示流程

1. **先演示通用体检**：打开 `reports/scms_generic/report_zh.html`，指出“同一份表不做业务假设时，先能看出 3 个整列为空、order_date 缺失 20.8%、status 是常量、数据卫生分 90.3”。
2. **打开运单报告**：先看顶部 740 → 617、96.1 → 100.0、103 隔离；强调“清洗后 100 分不代表数据没问题，而是剩下的行都通过了规定规则”。
3. **解释质量分**：四个维度及权重；展示缺失 Top 字段图表、规则命中图表。
4. **展示隔离表**：说明为什么不是直接删行，而是一个可复核的队列。
5. **展示业务指标**：准时率以“已交付运单”为分母；最弱月份和最弱供应商需要回到样本量看。
6. **切到代码**：`generic.py` 的类型推断与问题清单、`cleaning.py` 的 hard rules、`narrative.py` 的 JSON schema 校验、`llm.py` 的 API 调用。
7. **说明局限**：通用模式不推断业务规则，运单规则包 schema 固定，network 的 London 布局是领域包、通用图布局依赖手写 profile，演示口径，LLM 数字未逐项核验，无数据库连接。

命令行演示：

```bash
cd out/data-quality-copilot
PYTHONPATH=src python -m data_quality_copilot \
  -i data/shipments_raw.csv -o reports/sample --llm offline
```

## 常见追问

**Q: 为什么要做质量分，而不是把问题行都删掉？**  
A: 删掉会让表面指标变好，却掩盖数据源问题。现在对无法可靠修复的行进入隔离表并记录原因；报告同时显示清洗前后质量分和隔离数量。这样既能得到分析就绪集，也能把上游要改的地方反馈出去。

**Q: 通用模式是不是“什么都能自动清洗”？**  
A: 不是。通用模式只做**结构体检**：识别缺失、完全重复、类型可解析性、数值/日期分布和可疑列；安全清洗也只限去首尾空白和去完全重复行。它不会猜业务主键，不会把“运费含在货值中”这种业务文本变成 0，也不会替你定义准时率。业务规则需要显式 schema，这正是运单模式存在的意义。

**Q: 为什么清洗后是 100 分？**  
A: 100 分只表示“剩下的分析就绪集”在当前 14 个必填字段和规则下没有违规；不能说明数据没有业务问题。我们仍然保留隔离表和上游改进建议。

**Q: 准时率怎么算？**  
A: 分母是已交付运单（`status == Delivered` 且有有效送达日期）；分子是 `delivery_date <= promised_date`。平均运输周期是 `delivery_date - ship_date` 的均值。延误天数均值只对实际延误的运单求平均。规则口径直接写在字段字典里。

**Q: LLM 会不会编数字？**  
A: 会有风险。为此做了三层：传给模型的 prompt 只包含聚合指标；要求 JSON 结构并在 `validate_narrative` 校验字段、类型和 severity；任何失败都回落离线模板，报告会标出实际使用的引擎。坦白说，目前没有逐数字自动对源指标核验，这是下一版要加的。

**Q: 为什么不用外部 BI 工具 / 图表库？**  
A: 这个项目的展示目标是零依赖可复现：一个 HTML 文件即可打开，没有 CDN 或 JS 运行时；图表用内联 SVG。如果放到生产团队，我会优先接入现有 BI 平台，把这里的规则和指标层作为上游。

**Q: 如果要接入公司真实数据，要改什么？**  
A: ① 用数据库/数据仓库连接器替代 CSV；② 把参考别名表升级为受版本管理的主数据；③ 调度层已有 `scheduled_check.py` + JSONL 日志/Webhook 的薄封装，但生产还需增量处理、失败重试和监控平台化；④ 对 LLM 输入做字段白名单与脱敏；⑤ 给报告加访问控制和审计日志；⑥ 把规则测试从样例数据扩展到真实样本的回归集。

**Q: 怎么证明清洗是对的？**  
A: 一是单元测试覆盖日期/金额解析、别名映射、去重和质量分；二是隔离表保留原行和原因，可人工抽查；三是规则、别名表和评分权重都在代码/文档里，任何一个结果都能按相同输入复算。

**Q: 这个项目体现你什么能力？**  
A: 把业务口径翻译成可执行规则、对数据质量做量化、做可复核的报告、以及有边界地使用 AI；不是只调一个模型或只画一张图。

## 真实数据追加演示（USAID SCMS）

如果面试官问「这只是在合成数据上跑通吧」，可以接着讲：

> 我又拿公开的 USAID SCMS Delivery History 跑了一遍。先只取 Direct Drop 的 4,920 条，把字段显式映射到演示 schema：客户用目的国、发运日暂用采购订单发出日、始发国只采用能明确确认的制造地。结果 1,809 条分析就绪，3,111 条进入隔离；质量分从 84.5 到 100。最典型的问题不是重复，而是 1,900 条重量、1,927 条运费填的是 “Weight Captured Separately”“Freight Included in Commodity Cost” 这类业务文本，还有 1,018 条制造地无法明确映射到始发国。我没有把这些猜成 0 或猜一个国家，而是隔离并保留原因。这说明同一套规则面对真实数据时，会逼着你把口径和不可修复的边界讲清楚。

这一轮新增了 `--reference`（外部国家/供应商参考数据扩展）和 `--dataset-note`（真实数据来源与适配说明）两个 CLI 参数，报告会把来源与代理字段写出来。

## 通用模式追加演示

如果面试官问“你这不是只认运单字段吗”，可以打开 `reports/scms_generic/report_zh.html`：

> 同一份 SCMS 子集我强制切成通用模式，不预设 18 列 schema，让工具自己推断列类型、缺失、重复和异常。它找到 3 个整列为空、order_date 和 origin_country 各约两成缺失、status 只有一个值，数值列里 1,900/1,927 条不可解析，以及 0 条完全重复；数据卫生分 90.3。然后再看运单模式如何把这些结构问题翻译成准时率、隔离和业务建议。两张报告的分工很清楚：前者是诊断，后者是受业务规则约束的处理。

## 部分字段与任意输入（partial / 工程化）

如果面试官问“业务导出的数据经常缺字段、列名也不一样，怎么处理”，可以打开 `reports/sample_partial/report_zh.html`：

> 这份演示只给了 8 个字段，而且列名改成 `Shipment ID`、`Vendor Name` 这类英文别名。auto 模式在 14 个必填字段不齐时自动进入 partial，用内置别名把列对上；然后只用当前可用字段做清洗、去重、隔离和质量评分。缺的 10 个字段不会补 0，依赖它们的指标（成本、重量、件数、延误原因）在报告里逐项列出“不可评估”。740 行清洗后 677 行分析就绪、43 行隔离，质量分 96.8→98.8，准时率 77.2% 仍可算。  
> 输入层也做了工程化：CSV/TSV/空白分隔自动识别，`--no-header` 支持无表头，`.xlsx` 支持指定 sheet；列名对不上时可以用 `--column-map mapping.json` 显式映射，映射有重复目标或不存在源列会直接报错，不会静默改名。`--fail-under 95` 还能给 CI/定时任务返回非零退出码，方便把数据质量做成一道门。

## 数据契约、调度与通俗讲解

如果面试官问“你怎么知道这批数据能发布”“怎么放进日常流程”：

> 我把清洗/评分规则和数据验收标准分开了。验收标准写在 JSON 契约里，比如质量分至少 90、隔离率不超过 25%、分析就绪至少 1 行；运行时传 `--contract`，每道门打印实际值和通过状态，不通过时报告和隔离表照样写出，但退出码是 3。这样规则改代码要走测试，放行标准由业务在契约里改。调度用 `scripts/scheduled_check.py` 接到 cron/任务计划程序，每次运行有独立目录、一行 JSONL 日志，失败可以 POST Webhook；它不是生产监控平台，只是可运行的薄封装。输入侧还能接 partial/未知格式，以及 `.xlsx`、无表头、空白分隔。

大白话分步讲解和常见追问可直接看 [walkthrough.md](walkthrough.md)。

## 多层网络数据追加演示

如果面试官问“你还做过什么不是表格清洗的数据校验”或者“你怎么保证多张表之间对得上”，可以打开 `reports/london_network/report_zh.html`：

> 我把论文里的 London Multiplex Transport 原始数据做了一个 network 模式：它不是一个通用的图分析器，而是一个领域校验包。输入是 7 类文件：节点表、聚合层表、原始线路边、多重网络边、中断摘要、325 个中断场景文件和一个 Disruptions 目录。它检查 369 个节点是否唯一且坐标合法、503 条原始边引用的站点和线路是否都在清单里、441 条多重边引用的层/节点是否存在、325 个中断摘要与 325 个 `.edges` 文件是否一一对应、14 万条中断边的节点和层是否有效。结果是 0 个 error、1 个 warning——DISR338 是一条 `wimbledon -> wimbledon` 的站内中断记录，违反自环检查但业务上可确认，因此质量分 98.0。我没有把它直接删掉，而是保留 warning 和原始证据；`network-release-standard` 契约要求质量分 ≥ 95 且错误为 0，因此判 PASS。这个模式体现的是：先把数据结构和引用完整性校验清楚，再谈网络指标，不然算出的中心性/韧性可能建立在坏图上。

更多检查项、输入布局和边界见 [network_mode.md](network_mode.md)。

如果面试官追问“那这套是不是只能校验交通网络”，就打开 `reports/email_eu_core/report_zh.html`：

> 不是。我又加了一个 `layout: table-graph` 的通用图 profile 模式：用同一套 network 入口，读节点表和边表，检查节点主键、边的 source/target 引用、重复边、自环策略、权重、关系层、孤立节点和期望数量。为了证明它不是为交通数据量身定做的，我用了 SNAP 的 email-Eu-core 邮件网络：1005 个节点、25571 条有向关系、642 条自环（有向图中自环有明确语义，profile 允许，所以是 info 不扣分）、0 条重复边、0 个未知端点、0 个孤立节点；质量分 100，7 项 PASS、3 项不适用。差别在于：London 是写死的领域规则包；通用图是把字段位置和约束写在 profile 里，两者最终都输出问题清单、验收门和报告。它不做图算法，只做“图数据本身能不能信”的质检。

通用图的 profile 格式、检查项与如何换一份数据见 [graph_mode.md](graph_mode.md)。

## 简历可用的英文短句

- Built an AI-assisted shipment data quality pipeline (740-row synthetic sample): 103 rows quarantined with reasons, 617 analysis-ready rows, and a 96.1 → 100.0 weighted quality score.
- Designed reproducible quality rules (completeness, validity, uniqueness, consistency) and generated a self-contained HTML/Markdown report with inline SVG charts.
- Added an optional OpenAI-compatible narrative layer with aggregate-only prompting, JSON schema validation, and an offline template fallback.
- Validated the pipeline on the public USAID SCMS Delivery History dataset (4,920 Direct Drop rows → 1,809 analysis-ready, 3,111 quarantined), explicitly mapping proxy dimensions and quarantining nonnumeric business text instead of coercing it.
- Built a schema-free CSV profiler (column type inference, missingness, duplicate detection, numeric/date distributions, issue list, self-contained HTML report) plus automatic mode dispatch, with safe cleaning limited to whitespace trimming and exact-duplicate removal.
- Added partial-schema shipment mode: evaluates available canonical fields only, re-normalises quality weights when consistency checks are inapplicable, and reports unavailable metrics explicitly instead of imputing missing fields.
- Added explicit column mapping (alias inference + `--column-map` JSON), whitespace-delimited/no-header CSV, XLSX sheet reading, and `--fail-under` exit-code gating for repeatable data-quality checks.
- Added a JSON acceptance-contract layer (quality/quarantine/row-count gates, default mode, strict validation) and a scheduler-friendly wrapper that writes timestamped run folders, a JSONL run log, and optional Webhook alerts.
- Built a domain-specific network dataset validator for the London Multiplex Transport dataset (369 nodes, 503 raw edges, 441 multiplex edges, 325 disruption scenarios / 140,481 disruption edges): checked node/line/layer referential integrity, disruption-summary-to-file correspondence, self-loops and duplicate edges; reported 0 errors and 1 business-confirmed warning with a deterministic 98.0 quality score.
- Added a profile-driven generic graph validator (`layout: table-graph`) for arbitrary node/edge tables, covering primary-key uniqueness, endpoint referential integrity, duplicate edges, self-loop policy, weights, layers, isolated nodes and expected counts; validated it on the SNAP email-Eu-core network (1,005 nodes, 25,571 directed edges, 642 allowed self-loops) with 100.0 quality score and zero errors/warnings.

## 下一步（如果要继续做）

1. 给 LLM 叙述的数字增加自动对账（把报告数字回查 profile）。
2. 增加 DuckDB / SQLite 连接器，并加一个 `--source` 参数。
3. 把规则集改为 YAML/主数据，做到可配置、可版本化。
4. 增加采样检查界面（隔离表 HTML 视图中直接筛原因并处理）。
