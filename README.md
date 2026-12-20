# Data Quality Copilot

**给任意 CSV 做数据体检；遇到运单表，再多走一步——可复核的清洗、质量评分与发布门禁。**

面向数据分析 / 数据治理岗位的作品集项目（v0.6.0）。纯 Python 规则引擎：不猜业务、不悄悄改数；没有 API Key 也能完整跑通（LLM 叙述是可选项）。

![report preview](docs/report_preview.jpg)

**不想安装、只想看结果？** 直接打开在线示例报告（GitHub Pages，浏览器即可）：

- [合成运单样例：质量、清洗与业务摘要](https://baoxiuyu.github.io/data-quality-copilot/reports/sample/report_zh.html)——740 行→617 行可分析、103 行人工复核、重复运单号行 40→0（**合成数据**）
- [公开真实数据 USAID SCMS](https://baoxiuyu.github.io/data-quality-copilot/reports/scms/report_zh.html) · [London 网络结构校验](https://baoxiuyu.github.io/data-quality-copilot/reports/london_network/report_zh.html) · [通用图 email-Eu-core](https://baoxiuyu.github.io/data-quality-copilot/reports/email_eu_core/report_zh.html)
- 不想点网页：上面的截图就是结果预览。完整报告都在 `reports/`，均为自包含 HTML。

## 30 秒看懂

- **输入**：一份 CSV / TSV / Excel，或一个网络数据目录；列名可用中英文别名或自己提供映射。
- **自动分派**：字段齐全的运单表→ `shipment` 规则包；缺部分字段→ `partial`，缺失指标明确标为“不可评估”；普通表→ `generic` 只做结构体检；目录→ `network` 做跨文件引用校验（London 专用或通用图 profile）。
- **输出**：自包含 HTML / Markdown 报告、问题清单、清洗后的表、带原因的隔离表；可选 JSON 数据契约做质量门，不通过仍保留报告并以退出码 3 结束。
- **不做什么**：不自动猜业务主键、不补空值、不编造缺失指标、不把清洗决策交给 LLM。

## 我该怎么用？（按身份选入口）

| 你是谁 | 从这里开始 |
|---|---|
| 不懂代码 / 只想看成果 | 点上方的在线示例报告，**0 安装**，约 30 秒。 |
| 有 CSV / Excel，想直接点两下看结果 | 双击 `start-webui.bat`，或在依赖已装好后运行 `python run.py serve`，浏览器打开 `http://127.0.0.1:8770/`，上传文件或直接粘贴表格；**不调用大模型、原文件不改**。 |
| 有 CSV，想亲手试一遍 | 复制下面四行命令，需要 **Python 3.10+**；首次安装依赖视网络与镜像而定，可能要几分钟。 |
| 想换自己的数据 / 接入质量门或定时任务 | 看 [字段映射与模式](#快速开始按场景运行)、[数据契约](docs/contracts.md)、[定时运行](docs/scheduling.md)。 |
| 想做二次开发 | `src/data_quality_copilot/`、`tests/`（67 项测试）与下方[项目结构](#项目结构)。 |

## 照着复制粘贴（跑通样例）

```bash
git clone https://github.com/baoxiuyu/data-quality-copilot.git
cd data-quality-copilot
python -m pip install -r requirements.txt
python run.py -i data/shipments_raw.csv -o reports/my_first_run --llm offline
```

跑完打开 `reports/my_first_run/report_zh.html`（双击即可，离线可用）。`run.py` 直接调用项目源码，不需要 `pip install -e .`；如果依赖下载慢，可把第三行换成 `python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple`（清华镜像，可选）。如果 pip 长时间卡住，先确认网络/代理，或直接用**已经装好 pandas / numpy / openpyxl 的 Python** 运行第四行。Windows 若没有 `python` 命令，把 `python` 换成 `py -3`。上面用的是**合成样例** `data/shipments_raw.csv`；换成自己的表就把 `-i` 后面的路径改掉，完整参数见下文。

想安装成全局命令（可选）：`python -m pip install -e .`，之后可以用 `data-quality-copilot ...` 代替 `python run.py ...`。在部分网络环境里这一步可能较慢；不装也能用 `python run.py`。

## 本地网页工作台（上传 / 粘贴表格）

不想每次敲命令行，可以用本地网页界面：

```bash
python run.py serve
```

或者 Windows 直接双击 `start-webui.bat`（会优先用 `py -3`，否则用 `python`）。依赖与命令行模式相同：首次使用先 `python -m pip install -r requirements.txt`。浏览器会自动打开 `http://127.0.0.1:8770/`（端口被占用自动往后找）；按 `Ctrl+C` 停止，页面随之失效。

- **上传文件**：拖入或点选 CSV / TSV / TXT / XLSX / XLSM，单文件上限 15 MB；旧版 `.xls` 不支持，会提示先在 Excel 另存为 `.xlsx`。Excel 只读第一张工作表。
- **粘贴表格**：从 Excel / Google Sheets 复制一块带列名的区域，直接粘到“粘贴表格”页签；制表符或逗号分隔均可，按 UTF-8 文本处理。
- **模式选择**：默认“自动判断”（列名像运单才用运单规则包，否则做通用体检），也可以显式选“通用体检”。页面只提供 `auto` / `generic`；`partial`、`shipment`、`network` 等仍走命令行。
- **你会看到**：质量分（如有）、关键指标卡、最重要的几条发现，以及可点击的按钮：打开完整 HTML 报告、下载清洗后的 CSV、下载隔离明细（视模式而定）。
- **工作方式**：每个请求写入独立临时目录，**原文件不改**，离线模板不调用 LLM；结果只留在内存中的最近 8 次任务里，重启或停止服务后下载链接失效。重新运行时以新结果为准。
- **安全边界**：只监听 `127.0.0.1`，不面向公网或多用户；不是生产级服务。上传文件只在本次运行的内存与临时目录中处理，不会上传云端。
- **代码位置**：`src/data_quality_copilot/webui.py`（页面与 HTTP 服务，全部用 Python 标准库 `http.server`）、`tests/test_webui.py`（API 端到端测试）。

## 它不替你做决定

样例里的质量分、准时率和隔离数都是**演示口径**，不是行业标准，也不构成真实客户结论。具体边界见 [已知局限](#已知局限)：例如通用模式不做业务规则，`.xls` 不支持，LLM 叙述不替代人工核对。


## 这个项目解决什么问题

实际问题不是“缺一个画图工具”，而是：拿到一份 CSV 时不知道列类型是否可靠、缺失是否严重、重复是否真实、哪些列不能直接做指标；而原始运单里的日期格式、金额单位、国家/供应商写法、重复运单号和缺失字段又互相纠缠，分析结果不可复核。

通用模式先回答“这张表长什么样、哪里可疑”：

- 缺失单元格 / 缺失率 / 无缺失行；
- 列类型推断（数值、日期、文本、全空）与可解析率；
- 完全重复行；数值列的 Min/P25/中位/均值/P75/Max、负值、零值、1.5×IQR 离群点；
- 日期列的可解析数、最早/最晚、跨度；
- 低基数文本列的高频取值；
- 可行动的问题清单（含列名、证据和建议）。

它的“清洗”刻意保守：只去首尾空白、去完全重复行，**不做数值/日期强转、不补空值、不猜业务主键**。

当字段齐全时，运单规则包在上述体检之外继续做四步：

1. **清洗**：统一日期、数值、状态、国家、供应商别名；按运单号去重；无法可靠修复的记录进入隔离表并写明原因。
2. **量化质量**：对 14 个必填业务字段计算完整性、有效性、唯一性、一致性，加权得到清洗前后质量分。
3. **业务分析**：只基于分析就绪集计算准时率、平均运输周期、月度趋势、供应商差异、延误原因。
4. **报告**：输出自包含 HTML（内联 CSS/SVG，无外部依赖）与 Markdown；离线模板和 LLM 叙述两种引擎可切换。

 ```
 CSV
 │
 ├─ 任意 CSV ──→ generic.py ──→ generic_profile.json + report_zh.html/md
 │                                + cleaned_generic.csv
 │
 ├─ 14 个运单字段齐全？
 │    └─ 是 ──→ cleaning.py ──→ cleaned_shipments.csv / quarantine_shipments.csv
 │                    ├─ quality.py ──→ 四维质量评分与规则计数
 │                    └─ business.py ─→ 准时率 / 周期 / 月度 / 供应商
 │                                │
 │                    narrative.py (offline) / llm.py (optional)
 │                                │
 │                    reporting.py → report_zh.html / report_zh.md
 │
 └─ 否则，≥5 个可识别运单字段且含核心字段？
      └─ 是 ──→ partial.py ──→ cleaned_partial_shipments.csv / quarantine_partial_shipments.csv
                          ├─ 只评估可用字段；缺失指标明确标注
                          └─ partial_reporting.py → report_zh.html / report_zh.md
 ```

样例数据的结果：

| 指标 | 清洗前 | 清洗后 |
|---|---:|---:|
| 行数 | 740 | 617 |
| 综合质量分 | 96.1 | 100.0 |
| 必填空值 | 57 | 0 |
| 重复运单号行 | 40 | 0 |

同时：103 行进入人工复核队列；已交付 484 票，平均准时率 77.7%；最弱月份 2025-01（66.7%）；最弱供应商 Pacific Link Logistics（62.5%）。**样例数据是合成的，不含真实客户信息。**

若输入是一个网络数据集目录（见下文 network 模式），则不会走上面的单表分支，而是直接进入跨文件图数据校验。

## 快速开始：按场景运行

要求 Python 3.10+（实测 3.12）。

### 任意 CSV：通用体检

```bash
python -m pip install -r requirements.txt
PYTHONPATH=src python -m data_quality_copilot \
  -i data/your.csv -o reports/your_csv
```

不预设列名；自动尝试 UTF-8 / GB18030 等编码，以及逗号 / 分号 / Tab / 竖线 / 空白分隔。如果表里碰巧有完整的 14 个运单业务字段，会自动切到运单规则包；只有部分运单字段会进入 partial；想强制通用体检可加 `--mode generic`。

### 运单规则包

```bash
python scripts/generate_demo_data.py          # 重新生成样例原始数据（可选）
PYTHONPATH=src python -m data_quality_copilot \
  -i data/shipments_raw.csv -o reports/sample --llm offline
```

Windows PowerShell：

```powershell
$env:PYTHONPATH = "src"
python -m data_quality_copilot -i data/shipments_raw.csv -o reports/sample --llm offline
```

模式参数：

| 参数 | 行为 |
|---|---|
| `--mode auto`（默认） | 14 个运单字段齐全 → 运单规则包；否则 ≥5 个可识别运单字段且含核心字段 → partial；否则通用体检 |
| `--mode shipment` | 强制运单模式；缺字段会直接报错 |
| `--mode partial` | 强制部分运单模式；至少 5 个可识别字段且含核心字段 |
| `--mode generic` | 强制通用体检，即使它看起来像运单表 |
| `--mode network` | 强制网络数据集模式；输入必须是目录；按 profile 的 `layout` 分派 London 或通用图 |
| `--encoding` / `--delimiter` | 编码和分隔符，默认 `auto`；`--delimiter whitespace` 按连续空白切分 |
| `--no-header` | 无表头输入（列名变为 `col_1...`） |
| `--sheet` | Excel 工作表名或序号（仅 `.xlsx`/`.xlsm`） |
| `--column-map` | JSON 字段映射（源列名 → 标准字段名）；`shipment`/`partial`/`auto` 可用 |
| `--contract` | JSON 数据契约：默认模式、partial 的最低字段条件、质量门；不传则使用无门禁的内置默认契约 |
| `--fail-under` | 质量分阈值（0–100）；低于阈值仍写报告，但退出码为 3，便于 CI/定时任务拦截 |
| `--network-profile` | 网络 profile JSON；`layout: table-graph` 走通用图，`layout: london-multiplex` 或省略走 London 专用；仅 network / 目录 auto 可用 |

### 网络与图数据：结构和引用完整性

`network` 模式现在有两种布局，共用同一个入口和同一套 `network-release-standard` 契约（质量分 ≥ 95、结构/引用错误 = 0）：

- **London 多层交通网络**：内置领域规则包，不需要自己写 profile（`configs/london_network_profile.json` 也可以覆盖期望值）。
- **通用图（`layout: table-graph`）**：任何节点表 + 边表，通过 JSON profile 声明文件位置、列名、方向、自环策略和期望数量；校验器 `graph.py` 不假设是交通数据。

#### London Multiplex Transport

![network report](docs/network_report_preview.jpg)

把网络数据集当作“有约束的图”来校验，而不是只看 CSV 有没有空值：

```bash
PYTHONPATH=src python -m data_quality_copilot \
  -i "path/to/London_Multiplex_Transport/Dataset" \
  -o reports/london_network \
  --mode network \
  --network-profile configs/london_network_profile.json \
  --contract contracts/network_contract.json \
  --dataset-note "London Multiplex Transport 原始数据：只读结构校验，不改原文件"
```

它会读入 369 个节点、503 条原始线路边、13 条线路、3 个聚合层、441 条多重网络边、325 个中断场景以及 325 个中断 `.edges` 文件（共 140,481 条中断边），检查文件齐全性、节点 ID、线路、层引用、重复边、自环、中断摘要与文件的一一对应等。真实数据得到 **98.0 分、0 error、1 warning**（`DISR338` 一条站内中断记录），`network-release-standard` 契约（质量分 ≥ 95 且结构/引用错误 = 0）判 **PASS**。输出 4 个文件（`network_profile.json` / `network_issues.csv` / `report_zh.html` / `report_zh.md`）。

London 模式的布局、检查项、质量分公式、输入 profile 与契约见 [docs/network_mode.md](docs/network_mode.md)；真实数据报告在 [reports/london_network/report_zh.html](reports/london_network/report_zh.html)，截图在 [docs/network_report_preview.jpg](docs/network_report_preview.jpg)。

#### 通用图：节点表 + 边表，不限于交通

![email-Eu-core graph report](docs/email_eu_core_report_preview.jpg)

`data/external/email_eu_core/` 带了 SNAP 的 email-Eu-core 邮件网络（1005 个节点、25571 条有向邮件关系、42 个部门标签），用作“不是交通网络”的真实样例：

```bash
PYTHONPATH=src python -m data_quality_copilot \
  -i data/external/email_eu_core \
  -o reports/email_eu_core \
  --mode network \
  --network-profile configs/email_eu_core_graph_profile.json \
  --contract contracts/network_contract.json \
  --dataset-note "SNAP email-Eu-core（非交通网络示例）"
```

它会检查节点 ID 唯一/非空、边的 source/target 是否都在节点表、完全重复边、自环策略、权重、关系层、孤立节点和 profile 期望数量。email-Eu-core 的结果是 **100.0 分、0 error、0 warning、7 PASS / 3 N/A**；原始数据有 642 条自环（`u → u`），在 profile 里 `allow_self_loops: true`，因此是 info 提示、不扣分。输出文件是 `graph_profile.json` / `graph_issues.csv` / `report_zh.html` / `report_zh.md`（London 专用仍是 `network_profile.json` / `network_issues.csv`）。

它不是“丢进来就自动识别任意图”：要告诉它哪个文件是节点表/边表、哪些列是 ID/端点、有向还是无向、自环是否允许、期望多少行。profile 的完整字段、检查项、评分与如何换一份数据见 [docs/graph_mode.md](docs/graph_mode.md)；样例来源与引用见 [data/external/email_eu_core/SOURCE.md](data/external/email_eu_core/SOURCE.md)，报告在 [reports/email_eu_core/report_zh.html](reports/email_eu_core/report_zh.html)。

### 数据契约与质量门

契约是“这批数据能不能放行”的验收标准，与代码里的清洗/评分规则分开维护。内置 `contracts/shipment_contract.json`（质量分 ≥ 90、隔离率 ≤ 25%、至少 1 行就绪、generic 卫生分 ≥ 80）和 `contracts/scms_contract.json`（真实 SCMS 数据演示用，放宽到质量分 ≥ 80、隔离率 ≤ 70%、至少 1,000 行）。`--contract` 会打印每一门的实际值与要求，并把结果写进 JSON 摘要和报告顶部；未通过时退出码为 3，但不会丢掉报告和隔离表。

```bash
PYTHONPATH=src python -m data_quality_copilot \
  -i data/shipments_raw.csv -o reports/sample \
  --contract contracts/shipment_contract.json
```

契约的完整字段、校验规则和自定义示例见 [docs/contracts.md](docs/contracts.md)。

### 定时运行与告警

`scripts/scheduled_check.py` 为每次执行建带时间戳的独立目录，结果追加到 `runs/scheduled_runs.jsonl`，并在失败（或显式 `--always-notify`）时 POST 一条精简 JSON 到 Webhook；退出码区分通过、运行错误、门禁失败、通知失败和超时。

```bash
python scripts/scheduled_check.py \
  --input data/shipments_raw.csv \
  --contract contracts/shipment_contract.json \
  --runs-dir runs --label daily-shipments
```

把 CLI 自己参数放 `--` 之后，例如 `-- --mode partial --column-map mapping.json`。cron / Windows 任务计划程序 / GitHub Actions 示例与完整输出说明见 [docs/scheduling.md](docs/scheduling.md)。

### 通用模式输出

| 文件 | 内容 |
|---|---|
| `generic_profile.json` | 结构化体检结果：概览、列级统计、数值/日期统计、问题清单 |
| `generic_cleaning_log.json` | 通用模式实际做过的清洗动作 |
| `cleaned_generic.csv` | 仅去首尾空白、去完全重复行后的安全副本 |
| `report_zh.html` | 自包含中文报告（内联 CSS/SVG，无外部依赖） |
| `report_zh.md` | 同一份报告的 Markdown 版本 |

### 运单模式输出

| 文件 | 内容 |
|---|---|
| `report_zh.html` | 可直接用浏览器打开的中文报告（单文件，无外链） |
| `report_zh.md` | 同一份报告的 Markdown 版本 |
| `quality_report.json` | 全部结构化指标、规则计数与叙述内容 |
| `cleaned_shipments.csv` | 通过校验、去重后的分析就绪集 |
| `quarantine_shipments.csv` | 被隔离记录 + 隔离原因 |
| `cleaning_log.json` | 清洗动作计数与规则命中汇总 |

### 部分运单模式输出

| 文件 | 内容 |
|---|---|
| `report_zh.html` / `report_zh.md` | 部分字段运单报告：字段覆盖、不可评估指标、质量分与可算业务指标 |
| `partial_quality_report.json` | 部分模式质量分、可用/缺失字段、字段映射与规则计数 |
| `cleaned_partial_shipments.csv` | 只按当前可用规则清洗后的分析就绪集 |
| `quarantine_partial_shipments.csv` | 被当前可用规则隔离的记录与原因 |
| `partial_cleaning_log.json` | 实际执行的清洗动作与未执行的规则 |

### 网络模式输出

| 文件 | 内容 |
|---|---|
| `network_profile.json` | 完整结构化结果：summary、节点/层/边/中断统计、检查项、issue、源文件哈希、contract 与 gates |
| `network_issues.csv` | 一行一条 issue：severity、code、文件、行号、样例、建议 |
| `report_zh.html` | 自包含中文报告（内联 CSS/SVG，无外部依赖） |
| `report_zh.md` | 同一份报告的 Markdown 版本 |

### 通用图模式输出

| 文件 | 内容 |
|---|---|
| `graph_profile.json` | 完整结构化结果：meta、graph profile、summary、节点/边表统计、检查项、issue、源文件哈希、contract 与 gates |
| `graph_issues.csv` | 一行一条 issue：severity、code、文件、行号、实体、消息、建议 |
| `report_zh.html` | 自包含中文报告（内联 CSS/SVG，无外部依赖） |
| `report_zh.md` | 同一份报告的 Markdown 版本 |

## 通用 CSV 模式

![generic CSV report](docs/generic_report_preview.jpg)

通用模式的目标不是“自动修复一切”，而是先把任意 CSV 的结构性风险摆清楚：

- 总览：行数、列数、缺失率、缺失行数、完全重复行、类型分布和启发式“数据卫生分”。
- 列级：每列的空值/缺失率、唯一值、类型推断（数值/日期/文本/全空）、类型可解析率、标记和最多 5 个高频取值（≤20 个不同取值的文本列）。
- 数值列：可解析/不可解析计数、Min/P25/中位/均值/P75/Max、负值、零值、1.5×IQR 离群点。
- 日期列：可解析/不可解析、最早/最晚日期、跨度天数。
- 问题清单：每条都带级别、列名、证据和建议；可以按列筛选后决定要不要修。

“数据卫生分”是一个**结构启发式**，不是业务质量结论：完整性 50% + 唯一性 20% + 类型可解析率 30%；如果没有数值/日期列，按完整性 70% + 唯一性 30% 重标。详细定义与边界见 [docs/generic_mode.md](docs/generic_mode.md)。

通用模式**不调用 LLM**，也不会：

- 自动判断业务主键或“哪些重复是真实重复”；
- 把“运费含在货值中”这类业务文本猜成 0；
- 推断跨表关系、行业口径或业务规则。

这些需要领域 schema；本项目的 shipment 模式就是一个显式的领域规则包示例。若要在其他行业落地，应当先配置业务字段和规则，而不是让模型猜。

一张**非运单**的合成零售订单样例（12 列：订单号、日期、城市、渠道、品类、件数、金额、折扣率、配送天数、评分、国家、备注）可以直接跑：

```bash
python scripts/generate_retail_sample.py
PYTHONPATH=src python -m data_quality_copilot \
  -i data/retail_orders_sample.csv -o reports/retail_generic \
  --dataset-note "合成零售订单样例（非真实客户数据），用于展示通用 CSV 模式"
```

34 行 × 12 列，它会识别出 6 个数值列、1 个日期列、5 个文本列；1 行完全重复、1 行全空、1 个坏日期、若干缺失和两个非数值内容，数据卫生分 94.5。报告见 `reports/retail_generic/report_zh.html`。

同一份**真实**数据（SCMS）在通用模式下的效果：

```bash
PYTHONPATH=src python -m data_quality_copilot \
  -i data/scms_direct_drop_mapped.csv -o reports/scms_generic --mode generic \
  --dataset-note "公开真实数据演示：USAID SCMS Direct Drop 子集（通用模式）"
```

4,920 行 × 18 列、缺失单元格 19.3%、无完全重复行；识别出 3 个整列为空（priority / delay_reason / on_time_flag）和 order_date、origin_country、常量 status 三个需要注意的列，数据卫生分 90.3。这里没有用运单业务规则去补值，正体现了通用与运单规则的分工。

## 部分运单模式（partial）

![partial shipment report](docs/partial_report_preview.jpg)

真实导出经常只带一部分运单字段。`partial` 模式不要求凑齐 18 列，而是：

- 对**当前可用字段**做确定性清洗、去重、隔离和质量评分；
- 缺失字段不补造；一致性没有可适用检查时不计入总分，其余维度重新归一化；
- 只输出可用字段支撑的业务指标，依赖缺列的指标明确标为“不可评估”；
- 支持列名自动别名映射和 `--column-map` 显式 JSON 映射。

```bash
python scripts/prepare_partial_demo.py
PYTHONPATH=src python -m data_quality_copilot \
  -i data/shipments_partial_demo.csv -o reports/sample_partial \
  --dataset-note "合成运单局部演示：仅 8 个字段、英文别名列"
```

该演示是 740 行 × 8 列的英文别名字段表，自动进入 partial：识别 8/18 个字段，740→677 行分析就绪、43 行隔离，质量分 96.8→98.8；可算准时率（77.2%）、运输周期、月度和供应商，不可算总成本/总重量/总件数/延误原因。详见 [docs/partial_mode.md](docs/partial_mode.md)。

字段映射示例：

```json
{
  "Shipment ID": "shipment_id",
  "下单时间": "order_date",
  "发货时间": "ship_date",
  "到货时间": "delivery_date",
  "Supplier": "vendor_name",
  "订单状态": "status"
}
```

```bash
PYTHONPATH=src python -m data_quality_copilot \
  -i data/your_export.xlsx --sheet "运单明细" \
  --column-map mapping.json -o reports/your_partial
```

输入还支持空白分隔文本（`--delimiter whitespace`）、无表头（`--no-header`，列名 `col_1...`）和 Excel（`.xlsx`/`.xlsm`，`--sheet` 可传 0 起的序号或工作表名）。`--fail-under 95` 会把质量分不达标的运行以退出码 3 结束，便于放进 CI 或定时任务。完整口径与限制见 [docs/partial_mode.md](docs/partial_mode.md)。

## 真实数据演示（USAID SCMS）

![SCMS real-data report](docs/scms_report_preview.jpg)

用公开的 USAID SCMS Delivery History 数据集验证同一套清洗与报告流水线，而不是只在合成样例上展示。原始文件有 10,324 条发运记录、33 列；为让日期维度可解释，只取 `Fulfill Via = Direct Drop` 的 4,920 条。

| 指标 | 数值 |
|---|---:|
| 原始直发子集 | 4,920 |
| 分析就绪 | 1,809 |
| 进入人工复核 | 3,111 |
| 质量分（清洗前 → 清洗后） | 84.5 → 100.0 |
| 已交付 | 1,809 |
| 平均准时率 | 93.2% |
| 平均运输周期 | 127.2 天 |

真实数据暴露的问题和合成样例不同：1,900 行重量、1,927 行运费填的不是数值，而是「Weight Captured Separately」「Freight Included in Commodity Cost」等业务说明；1,018 行制造地无法明确映射到始发国。这些行都被保留在隔离表里并附原因，而不是被猜一个值。来源、字段映射与限制见 [docs/scms_demo.md](docs/scms_demo.md)。

复现命令：

```bash
python scripts/prepare_scms_demo.py
PYTHONPATH=src python -m data_quality_copilot \
  -i data/scms_direct_drop_mapped.csv -o reports/scms --llm offline \
  --reference data/scms_reference.json \
  --dataset-note "公开真实数据演示：USAID SCMS Delivery History Dataset；仅 Direct Drop 子集；字段由 prepare_scms_demo.py 适配"
```

## 接入 LLM（可选）

以下叙述层**只用于运单规则包**（通用模式不调用 LLM）。默认 `--llm auto`：只有检测到 API Key 才调用 LLM，否则使用离线模板。可用 `--llm api` 强制调用，或 `--llm offline` 强制离线。

```bash
cp .env.example .env    # 填 Base URL / Key / 模型名后自行加载到环境变量
export DQC_LLM_API_KEY="your-key"
export DQC_LLM_BASE_URL="https://api.openai.com/v1"
export DQC_LLM_MODEL="gpt-4o-mini"
PYTHONPATH=src python -m data_quality_copilot \
  -i data/shipments_raw.csv -o reports/sample --llm auto
```

任何 OpenAI-compatible `/chat/completions` 接口都可以。LLM 只收到聚合指标，不接收运单明细；返回内容会被解析为 JSON 并做结构校验，校验失败时回退到离线模板。报告里会如实标注引擎：`openai-compatible` 或 `offline-template`。

## 项目结构

```
data-quality-copilot/
├─ src/data_quality_copilot/
│  ├─ io_utils.py        编码/分隔符/空白/无表头/XLSX 读取与容错
│  ├─ generic.py         任意 CSV 的结构体检、类型推断与问题清单
│  ├─ generic_reporting.py  通用体检 HTML/Markdown 报告
│  ├─ mapping.py         中英文列别名推断与显式 column map 校验
│  ├─ partial.py         部分字段运单的清洗、质量与可评估指标
│  ├─ partial_reporting.py  部分字段运单报告
│  ├─ network.py        多层交通网络目录的结构/引用校验
│  ├─ network_reporting.py  网络体检 HTML/Markdown 报告
│  ├─ graph.py          profile 驱动的通用图校验（节点/边/属性/期望）
│  ├─ graph_reporting.py  通用图体检 HTML/Markdown 报告
│  ├─ contract.py        数据契约校验、默认模式与验收门计算
│  ├─ contract_report.py 报告中的验收门区块
│  ├─ monitor.py         调度运行摘要、Webhook POST、JSONL 日志
│  ├─ reference.py      列策略、日期/数值列、别名表
│  ├─ cleaning.py       解析、规范化、去重、隔离
│  ├─ quality.py        完整性 / 有效性 / 唯一性 / 一致性
│  ├─ business.py       准时率、周期、月度、供应商、延误原因
│  ├─ narrative.py      离线模板、提示词、JSON 校验
│  ├─ llm.py            OpenAI-compatible 调用
│  ├─ reporting.py      HTML/Markdown 与内联 SVG 图表
│  ├─ cli.py            参数与编排
│  └─ webui.py          本地网页工作台（上传 / 粘贴 / 结果下载，仅自动与通用模式）
├─ scripts/generate_demo_data.py
├─ scripts/generate_retail_sample.py  合成零售订单样例（非运单 schema）
├─ scripts/prepare_scms_demo.py   公开 SCMS 数据 → 演示 schema 的适配脚本
├─ scripts/prepare_partial_demo.py  合成运单 → 8 列/英文别名 partial 演示
├─ scripts/scheduled_check.py  可被 cron/任务计划程序/CI 调用的运行封装
├─ contracts/           数据契约（shipment_contract.json、scms_contract.json）
├─ configs/london_network_profile.json  网络数据期待值（数量/线路/坐标范围）
├─ configs/email_eu_core_graph_profile.json  email-Eu-core 通用图样例 profile
├─ tests/test_core.py       运单规则包与已有端到端测试
├─ tests/test_generic.py    通用体检、编码/分隔符和自动模式测试
├─ tests/test_partial.py    字段映射、partial、无表头/空白/XLSX 与 CLI 测试
├─ tests/test_contract.py   契约校验、验收门与契约 CLI 测试
├─ tests/test_monitor.py    日志、Webhook 与定时运行器测试
├─ tests/test_network.py    合成网络 fixture、issue 分级与 network CLI
├─ tests/test_graph.py      通用图 fixture、异常路径、CLI 与真实 email-Eu-core
├─ data/                合成运单 + partial 演示 + 合成零售 + SCMS 适配数据 + SNAP email-Eu-core（data/external/）
├─ reports/sample/      合成样例输出
├─ reports/sample_partial/ 8 字段/英文别名的 partial 演示输出
├─ reports/scms/        真实数据演示输出
├─ reports/scms_generic/ 同一真实数据的通用体检输出（强制 generic 模式）
├─ reports/retail_generic/ 合成零售订单的通用体检输出
├─ reports/london_network/ 真实 London Multiplex 数据的网络校验输出
├─ reports/email_eu_core/  SNAP email-Eu-core 的通用图校验输出
└─ docs/                字段字典、通俗讲解、面试讲法、模式/契约/调度说明、报告截图
```

## 运单模式的质量评分口径

仅对 14 个必填业务字段评分：

- 完整性 35%：缺失单元格占比的反面。
- 有效性 25%：日期不可解析、数值不可解析、字段域不合法的单元格占比的反面。
- 唯一性 20%：`shipment_id` 重复行的反面。
- 一致性 20%：日期顺序、状态与交付日期、准时标记与交付日期等规则的行级一致性。

这是**演示口径**，不是行业标准。不同组织可以调整权重或替换为 Soda / Great Expectations 等规则引擎；重点是把“分数怎么来的”写清楚、可复算。通用模式的“数据卫生分”是另一套结构启发式，定义见 [docs/generic_mode.md](docs/generic_mode.md)。

## 设计取舍

- **先规则、后 LLM**：清洗和质量判断不交给模型；模型只改写叙述，且以离线模板兜底。
- **通用模式不猜业务**：任意 CSV 只做结构体检和安全清洗（去空白、去完全重复行）；业务主键、单位、缺失含义和行业规则留给显式 schema。
- **模式自动探测但可强制**：`auto` 先看 14 个必填字段是否齐全，否则看是否有足够多的运单字段进入 partial（≥5 且含核心字段），否则走通用体检；更细的领域规则需要显式 schema，避免拿着错误 schema 硬解释。
- **隔离而不是悄悄删除**：缺关键字段或无法可靠修复的行进入隔离表，保留原因以便人工确认。
- **聚合输入**：发给 LLM 的是质量计数、清洗计数和业务汇总，不是单条运单明细。
- **无外部资源**：HTML 报告内联 CSS 和 SVG，不依赖 CDN、图表库或 JavaScript 运行时。
- **可复现**：样例数据由固定随机种子生成，指标计算有确定性测试。
- **规则与验收分离**：清洗和评分口径在代码里，发布标准放在 `--contract` 的 JSON 契约；门禁失败先保留证据再返回非零退出码。
- **调度不绑死平台**：`scheduled_check.py` 不内置常驻服务，交给 cron / 任务计划程序 / CI；日志是 JSONL，不依赖数据库。

## 测试

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

67 个测试覆盖日期/数值解析、别名映射与扩展、清洗后性质、质量评分、离线/LLM 叙述校验、通用 CSV 体检、编码/分隔符/空白/无表头/XLSX 读取、字段映射、partial 质量与指标、模式自动分派、数据契约与验收门、CLI 端到端、Webhook 与定时运行器、London 网络数据（干净合成目录、自环 warning、缺失文件/未知引用 error、报告与 CLI）、通用图数据（干净/脏 fixture、有向/无向重复、权重/层、允许自环、profile 校验、CLI 与真实 email-Eu-core），以及本地网页工作台的 HTTP 接口与错误路径（5 项）。

## 已知局限

- 通用模式是**描述性体检**：它不识别业务主键、不推断跨表关系，也不替用户定义“什么算错误”。要做运单之外的业务规则，需要新增 schema/规则包。
- 运单规则包仍只支持固定的 14 个必填业务字段和其 4 个辅助字段；接入新行业或新系统需要 schema 适配。
- partial 模式只对可识别字段执行规则，字段识别不足或核心字段缺失时直接报错；没有 `shipment_id` 时去重退化为整行相同去重，无法识别“同一票但字段略有差异”的重复。
- 自动字段映射依赖内置中英文别名；别名表未覆盖的非标准列名需要 `--column-map` 显式指定。`--column-map` 不能与 `--mode generic` 同用；`auto` 映射后仍落入 generic 时，映射不参与通用体检。
- `.xls` 旧格式不支持；XLSX 只读当前指定工作表，不处理公式重算（读取缓存值）。
- 通用模式的类型推断是启发式：邮编、账号可能被识别为数值，`日/月` 顺序歧义、日期边界和时区需要人工确认；识别结果不修改原值。
- 通用模式的“安全清洗”只去首尾空白、去完全重复行；它不会填充缺失，也不会把“NA”改成空值或把 `$1,200` 强制变数字。
- 日期和数字解析以 `DATE_FORMATS` 列表与常见格式为主，尚未做本地化小数点/时区处理。
- LLM 只做结构校验，**没有逐数字对源指标做自动核验**；正式使用时应对叙述做规则化核对或人工复核。
- 合成数据里的规则命中是按演示需要注入的，不代表任何真实客户的实际情况。
- SCMS 演示中的 `customer_id` 使用国家、`ship_date` 用采购订单日期作为代理，`origin_country` 只从明确的制造地信息解析；这些是分析适配字段，不等同于真实系统口径。
- SCMS 原始数据中的“运费含在货值中”“重量另记”等业务文本无法自动转为数字，当前进入隔离表；后续可接入主数据或人工补录流程，而不是把文本强行转成 0。
- 没有数据库连接、权限、增量处理和生产级监控平台；`scheduled_check.py` 只是文件落地 + Webhook 的调度封装，不是完整可观测性系统。
- London 布局是领域规则包（节点/层/原始边/多重边/中断摘要/中断文件）；换成别的网络数据不能直接套 London profile，要么写一个 `layout: table-graph` 通用 profile，要么给 London 风格数据写新 adapter。
- 通用图模式仍受 profile 约束：能读节点表+边表并映射列名，但不是任意图格式解析器，不会自动识别哪个文件是节点表/边表；也不计算度、中心性、社区等图分析指标。
- 网络模式不检查节点地理拓扑/连通性，也不假设多重网络是原始线路边的简单子集（两者权重语义不同）；它检查的是结构、引用和清单一致性。
- 网络/图数据质量分 `100 - 8×error - 2×warning` 是项目自定的演示口径；阈值/期望数量在 `configs/london_network_profile.json` / `configs/email_eu_core_graph_profile.json` 与 `contracts/network_contract.json` 里，属于可修改的声明而不是行业标准。
- `email-Eu-core` 是公开研究数据，仅作演示，引用与再分发注意项见 `data/external/email_eu_core/SOURCE.md`。
- 本地网页工作台面向单机自用：一次只处理一个上传（并发请求会收到 429），结果仅保存在内存里的最近 8 次任务中；页面只开放 `auto` / `generic`，文件上限 15 MB，不支持 `.xls` 或联网抓取。

## 面试时可以怎么讲

先用大白话理解：[docs/walkthrough.md](docs/walkthrough.md)（分步讲解 + 30 秒/追问版）。面试讲法见 [docs/interview_guide.md](docs/interview_guide.md)；字段定义见 [docs/data_dictionary.md](docs/data_dictionary.md)；契约见 [docs/contracts.md](docs/contracts.md)；调度见 [docs/scheduling.md](docs/scheduling.md)。

## License

代码以 MIT 协议开源，见 [LICENSE](LICENSE)。第三方公开数据（如 `email-Eu-core`）的引用与再分发说明见对应数据目录下的 `SOURCE.md`；合成/脱敏演示数据不代表任何真实客户的业务情况。
