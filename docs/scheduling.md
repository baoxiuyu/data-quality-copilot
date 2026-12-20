# 定时运行、日志与告警

项目本身不内置常驻调度器；`scripts/scheduled_check.py` 是一个可被系统调度器或 CI 调用的薄封装。它做四件事：

1. 在 `runs/` 下为每次执行建一个带时间戳的独立目录；
2. 调用 `data_quality_copilot`（契约、字段映射、模式等参数原样透传）；
3. 把结果追加到 `runs/scheduled_runs.jsonl`（一行一次运行）；
4. 失败（或显式要求 `--always-notify`）时向 Webhook 发送精简 JSON 告警。

## 基础用法

```bash
python scripts/scheduled_check.py \
  --input data/shipments_raw.csv \
  --contract contracts/shipment_contract.json \
  --label daily-shipments
```

传入 CLI 自己的参数时放在 `--` 之后（因为 `--input`、`--contract`、`--no-header` 等同名参数在这里可能有歧义）：

```bash
python scripts/scheduled_check.py \
  --input data/shipments_partial_demo.csv \
  --contract contracts/shipment_contract.json \
  --label partial-feed \
  -- --mode partial --column-map mapping.json --fail-under 95
```

每个运行目录包含：

| 文件 | 内容 |
|---|---|
| `report_zh.html` / `report_zh.md` | 原始产物（按所选模式生成） |
| `quality_report.json` 或 `partial_quality_report.json` / `generic_profile.json` | 结构化质量结果，含 `contract` 与 `gates` |
| `run_summary.json` | 本次调度摘要：时间、退出码、状态、模式、门禁结果、Webhook 结果、log 路径等 |
| 清洗/隔离/日志文件 | 与直接运行 CLI 时相同 |

`runs/scheduled_runs.jsonl` 每行包含：`run_at`、`label`、`input`、`outdir`、`exit_code`、`status`、`mode`、`duration_ms`、`gates`、`webhook` 等。`status` 为 `pass`、`gate_failed`、`error` 或 `timeout`。

## 参数说明

| 参数 | 含义 |
|---|---|
| `-i, --input` | 必填，输入文件（CSV/TSV/空白/XLSX） |
| `--contract` | 契约 JSON；不传则用内置默认契约（无门禁） |
| `--runs-dir` | 运行目录根，默认项目下 `runs/` |
| `--log-file` | JSONL 日志路径，默认 `<runs-dir>/scheduled_runs.jsonl` |
| `--label` | 日报/任务的人类可读标签，写进日志和告警 |
| `--webhook-url` | HTTP(S) 告警地址；不传则读环境变量 `DQC_ALERT_WEBHOOK` |
| `--always-notify` | 通过时也发 Webhook（适合每日摘要） |
| `--timeout` | 单次 CLI 超时秒数，默认 600 |
| `--verbose` | 在终端显示被捕获的 CLI 输出 |
| `--` 后面的参数 | 原样传给 `data_quality_copilot`（例如 `--mode`、`--sheet`、`--column-map`、`--fail-under`） |

## 退出码与告警

| 退出码 | 情况 |
|---|---|
| 0 | 运行成功，质量门全部通过 |
| 2 | CLI 参数/输入/生成报告出错 |
| 3 | 质量门未通过（报告和证据仍然写出） |
| 4 | 质量门通过，但请求的 Webhook 发送失败 |
| 124 | 子进程超时 |

Webhook 收到的是小 JSON，包含 `event`、`status`、`run_at`、`label`、`input`、`outdir`、`exit_code`、`mode`、`contract`、`failed_gates`。数据本身的明细不会发出去；但注意 `input`/`outdir` 是本地路径，接第三方通知服务前请确认可以接受。

告警 POST 失败不会覆盖原本的退出码：比如门禁失败返回 3，同时日志里会记录 Webhook 失败。如果需要确认通知是否成功，看 `run_summary.json` 的 `webhook` 字段或终端最后几行。

## 系统调度示例

**Linux cron（每天 07:00）**

```cron
0 7 * * * cd /path/to/data-quality-copilot && DQC_ALERT_WEBHOOK="https://hooks.example.com/xxx" /usr/bin/python3 scripts/scheduled_check.py --input /data/shipments.csv --contract contracts/shipment_contract.json --label daily-shipments >> /var/log/dqc.log 2>&1
```

**Windows 任务计划程序**

- 程序：项目使用的 `python.exe`；
- 参数：`scripts\scheduled_check.py --input data\shipments.csv --contract contracts\shipment_contract.json --label daily-shipments`；
- 起始于：项目根目录。

**GitHub Actions 定时任务**（只示意，需自行加 checkout / Python 设置）

```yaml
on:
  schedule:
    - cron: "0 23 * * *"
jobs:
  quality:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: python -m pip install -r requirements.txt
      - run: python scripts/scheduled_check.py --input data/shipments.csv --contract contracts/shipment_contract.json --label daily-shipments
        env:
          DQC_ALERT_WEBHOOK: ${{ secrets.DQC_ALERT_WEBHOOK }}
```

## 限制与建议

- 这是文件落地 + Webhook 的“最小可运行监控”，不是 Prometheus/邮件队列/值班系统；没有重试队列和告警冷却。
- 运行目录按时间命名不会自动清理；长期运行需要为 `runs/` 设保留策略。
- 不要把敏感原始数据路径和内部 Webhook 地址写进公开仓库。
- 建议把契约文件一起做版本管理；阈值调整时在 PR 里说明原因并对比历史报告。
- 本地测试 Webhook 可以用任意接收 POST 的测试端点；不要向生产地址发送测试告警。
