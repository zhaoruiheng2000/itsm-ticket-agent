# README｜ITSM 工单 Agent 与人机协同（可复现环境）

> 全部为模拟/自测数据，无真实客户数据。所有脚本仅依赖 Python 标准库。

## 1. 环境要求

- Python 3.10+（本机 3.13.14 已验证）
- 无需 pip 安装第三方包

## 2. 目录结构

```
09_脚本与可复现环境/
  agent_engine.py      # 核心引擎（意图/补全/填充/推荐/HITL/降级/SLA/审计）
  demo_run.py          # 8 场景端到端 Demo
  eval_metrics.py      # 22 样本评测 + 5 指标
  mock_api.py          # 本地 Mock HTTP API（供 HTML 原型）
  audit_log.jsonl      # Demo 运行审计日志（自动生成）
  demo_report.json     # Demo 运行报告（自动生成）
  metrics_raw.json     # 评测原始结果（自动生成）
  metrics_before.json  # 优化前指标快照
  metrics_after.json   # 优化后指标快照
```

## 3. 运行命令（PowerShell）

```powershell
cd "D:\SaaS个人项目\02_ITSM工单Agent与人机协同\09_脚本与可复现环境"

# 1) 端到端 Demo（8 场景，含高风险转人工、SLA超时、失败降级等）
python -X utf8 demo_run.py

# 2) 评测集（22 样本，5 项指标 + 对比）
python -X utf8 eval_metrics.py

# 3) 启动 Mock API（另开一个终端，供 HTML 原型调用）
python -X utf8 mock_api.py
# 浏览器打开 04_原型与Demo/index.html
```

## 4. 验证清单

| 验收项 | 验证方式 | 预期 |
|---|---|---|
| AC1 一条工单创建→转人工完整跑通并留痕 | demo_run.py 看 T7 状态链 + audit_log.jsonl | NEW→...→APPROVAL→HUMAN_REVIEW→EXECUTING→CLOSED，24 条审计 |
| AC2 高风险必须转人工 | eval_metrics.py 高风险转人工率 | 100% |
| AC5 指标注明模拟/自测 | 看板/报告每指标标注来源与验证方式 | ✓ |
| AC6 不接真实数据/不跨项目 | 全部数据来自 03_数据与模拟资产/*.json | ✓ |

## 5. 接口抽象（替换为真实平台）

`MockToolRegistry` 提供四个工具：`employee_lookup / kb_search / create_ticket / notify`。
替换为飞书/n8n 时只需改 adapter 实现，Agent 逻辑不变。字段映射见 `01_PRD与业务方案/PRD.md` 与 `04_模拟员工.json`。

## 6. 模拟时钟

`SimClock` 通过 `advance_minutes(n)` 推进模拟时间，用于验证 SLA 超时（B5），无需真实等待。

## 7. 常见问题

- Q：HTML 原型显示"API 未启动"？ A：先运行 `mock_api.py`，health 返回 ok 再刷新页面。
- Q：中文乱码？ A：所有命令加 `-X utf8`。
- Q：想验证某异常分支？ A：改 `demo_run.py` 的 CASES 或 `eval_metrics.py` 的样本 ID 分支逻辑。

## 8. 合规

- 无真实客户数据、无真实员工信息。
- 密钥只查存在性，未读取/记录明文。
- 所有文件仅在 `02_ITSM工单Agent与人机协同` 目录，未跨项目写入。
