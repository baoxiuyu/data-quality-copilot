# 数据契约与验收门

数据质量工具很容易变成“跑一堆规则，结果没人知道能不能发布”。这份项目把**清洗规则**和**验收标准**分开：

- 清洗/评分规则写在代码里，是固定口径，改了要升级版本、重跑测试，避免有人悄悄改标准；
- 验收标准放在一个可审阅的 JSON 文件里（本项目的 **contract**），由业务负责人决定“这批数据达到什么条件才能交给下游”。

契约只在 CLI 显式传入 `--contract` 时生效。没有传契约时使用内置默认契约（`shipment-delivery-default`），不启用任何验收门，保持 v0.3.0 及以前的行为不变。

## 契约字段

顶层全部字段必填（可以只写需要覆盖的字段，程序会和内置默认契约合并）：

| 字段 | 取值 | 含义 |
|---|---|---|
| `name` | 非空字符串 | 契约名称，写进 JSON 摘要和报告 |
| `version` | 非空字符串 | 契约版本（业务方维护，不是软件版本） |
| `description` | 非空字符串 | 用途说明 |
| `default_mode` | `auto` / `shipment` / `partial` / `generic` | 没有传 `--mode` 时使用的模式 |
| `partial.min_fields` | 1–18 的整数 | 进入 partial 所需的最少可识别字段数 |
| `partial.require_core_fields` | 布尔值 | 进入 partial 是否必须至少有一个核心字段 |
| `gates.min_clean_quality` | 数字 0–100，或 `null` | shipment/partial：清洗后质量分下限 |
| `gates.max_quarantine_rate` | 数字 0–1，或 `null` | shipment/partial：人工复核队列占比上限 |
| `gates.min_clean_rows` | 非负整数，或 `null` | shipment/partial：分析就绪行数下限 |
| `gates.min_generic_hygiene` | 数字 0–100，或 `null` | generic：通用体检卫生分下限 |

未知键、未知模式、越界数值、错误类型都会直接报错（退出码 2），不会带着错误契约继续跑。

内置契约在 `contracts/` 下：

- `shipment_contract.json`：演示口径。要求 shipment/partial 清洗后质量分 ≥ 90、隔离率 ≤ 25%、至少 1 行就绪；generic 卫生分 ≥ 80。
- `scms_contract.json`：用于真实 SCMS 数据演示。thresholds 更宽（质量分 ≥ 80、隔离率 ≤ 70%、至少 1,000 行就绪；generic 卫生分 ≥ 70），因为真实数据有大量需要人工复核的记录。

## 使用方式

```bash
PYTHONPATH=src python -m data_quality_copilot \
  -i data/shipments_raw.csv -o reports/out \
  --contract contracts/shipment_contract.json
```

传入契约后：

- 运行结束会打印 `acceptance: PASS/FAIL · <契约名> v<版本> (source=...)` 以及每条门的实际值、要求、通过/失败；
- JSON 摘要（`quality_report.json` / `partial_quality_report.json` / `generic_profile.json`）里的 `contract` 和 `gates` 字段记录契约来源与每条检查结果；
- HTML/Markdown 报告顶部增加“验收契约”区域；
- 未通过时**仍然会写出报告、清洗结果和隔离表**——质量门只影响退出码和通知，不会丢掉证据。
- 未通过时进程退出码为 3；报告生成失败等运行错误为 2；通过为 0。

`--fail-under N` 仍然可用，它是额外追加的一条 CLI 质量门槛（对当前模式的分数：shipment/partial 用清洗后质量分，generic 用卫生分）。它和契约门叠加，任何一条不过都返回 3。

## 创建自己的契约

先复制一份内置契约，然后改 `gates` 和 `default_mode` 即可。例如有的流水线只提供 8 个运单字段，可以这样把默认模式固定为 partial：

```json
{
  "name": "ops-partial-feed",
  "version": "1.0",
  "description": "运营局部字段日报：质量分≥90，隔离率≤10%",
  "default_mode": "partial",
  "partial": {"min_fields": 5, "require_core_fields": true},
  "gates": {
    "min_clean_quality": 90,
    "max_quarantine_rate": 0.10,
    "min_clean_rows": 600,
    "min_generic_hygiene": 80
  }
}
```

如果要求“所有字段齐全才能发布”，应把 `default_mode` 设为 `shipment`；这样缺字段时直接报错，而不是悄悄走 partial。

## 边界与限制

- 这些阈值是**批次级验收口径**，不是统计显著性或风险模型；选择多少合适要由业务方和历史分布决定。
- 契约校验是严格的：写错字段名不会被忽略，不会被当成“少一条门”悄悄通过。
- 当前只支持本项目内置的 18 字段运单 schema；接入新领域需要同时增加 schema 和对应规则包。
- 契约只影响门禁和报告，不会自动修正数据；通过门禁也不等于数据在统计上无偏。
- 调度、Webhook 通知在 `scripts/scheduled_check.py` 里实现，见 [scheduling.md](scheduling.md)。
