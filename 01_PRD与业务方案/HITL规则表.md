# HITL 规则表（Human-In-The-Loop）

> 核心原则：**AI 执行、人决策**——低风险可自动，高风险必须人拍板。任何规则冲突时，取最保守档（HUMAN）。

## 1. 三档自动化定义

| 档位 | 代号 | AI 可做 | 人必须做 | 目标占比（模拟） |
|---|---|---|---|---|
| AI 自动 | `AUTO` | 分类/补全/推荐/校验/建单/通知 | 事后抽检 10% | 40% |
| 低风险自动 | `AUTO_AUDIT` | 分类/补全/推荐/生成草稿 | 执行前确认 1 次 | 35% |
| 高风险转人工 | `HUMAN` | 仅归集信息 + 给建议 | 决策 100% | 25% |

## 2. 默认档位映射（按类型）

| 类型 | 默认档 | 说明 |
|---|---|---|
| T1 access_grant | AUTO | 权限开通，策略校验通过即执行 |
| T2 software_install | AUTO | 免费/有授权软件自动安装；商业席位缺库存→AUTO_AUDIT |
| T3 network_issue | AUTO_AUDIT | 影响面需人确认优先级 |
| T4 hardware_failure | AUTO_AUDIT | 资产与症状需人确认 |
| T5 data_export | HUMAN | 数据外发/敏感字段 |
| T6 prod_change | HUMAN | 生产变更 |
| T7 security_incident | HUMAN | 安全事件 |

## 3. 强制转人工信号（任一命中即 HUMAN，不可覆盖）

| ID | 信号 | 匹配方式 | 命中理由 |
|---|---|---|---|
| F1 | 生产环境 / prod / 线上 | 关键词 | 生产变更高风险 |
| F2 | 全量 / 批量导出 / 第三方 / 供应商 / 外部 | 关键词 | 数据外发风险 |
| F3 | 手机号 / 身份证 / 密码 / PII | 关键词 | 敏感数据访问 |
| F4 | 钓鱼 / 异地登录 / 账号异常 / 泄露 / 入侵 | 关键词 | 安全事件 |
| F5 | category ∈ {data_export, prod_change, security_incident} | 分类 | 高风险类默认 |
| F6 | 用户说"转人工/找个人/机器人听不懂" | 用户显式 | 用户主动要求 |

**覆盖关系**：`final_tier = HUMAN if any(F hit) or dynamic_upgrade else default_tier`

## 4. 动态升级规则（异常触发）

| 异常 ID | 场景 | 升级后档位 |
|---|---|---|
| B1 | 槽位 3 轮仍缺 | AUTO_AUDIT |
| B2 | 意图模糊 | AUTO_AUDIT（临时，澄清后回原档） |
| B3 | 知识无命中 | HUMAN |
| B4 | 建单工具失败 | HUMAN；仅通知失败不升级 |
| B5 | SLA 超时 | HUMAN（升级决策） |
| B7 | 用户否定建议 | HUMAN |
| B8 | 权限不足 | HUMAN |

## 5. 人工决策节点清单（状态机中 executor=HUMAN）

| 节点 | 触发 | 人做什么 |
|---|---|---|
| CLARIFYING | 意图模糊 | 选 Top2 意图 |
| CONFIRM | AUTO_AUDIT 执行前 | 确认/修改草稿 |
| APPROVAL | 审批流 | 批准/驳回 |
| HUMAN_REVIEW | 高风险/降级 | 决策执行或关闭 |
| SLA_ESCALATED | 超时 | 决定是否加派资源 |
| RESOLVED | 处理完成 | 确认解决 |

## 6. 权限矩阵

| 角色 | 读工单 | 建单 | 执行动作 | 审批 | 全量审计 |
|---|---|---|---|---|---|
| 员工 | 仅自己的 | 提单 | ✗ | ✗ | ✗ |
| AI Agent | 按 scope | 草稿 | 仅 AUTO/AUTO_AUDIT确认后 | ✗ | 写 |
| 处理人 | 分配的 | ✗ | ✓ | ✗ | ✗ |
| 审批人 | 待审批的 | ✗ | ✗ | ✓ | ✗ |
| 安全员 | 全部 | ✗ | ✗ | ✗ | ✓ |

## 7. 审计留痕字段（每条决策必写）

```json
{
  "ts": "2026-12-22T09:05:00+08:00",
  "ticket_id": "TK-20261222-0001",
  "actor": "AI|HUMAN|<user_id>",
  "action": "ticket.hitl_decision",
  "payload": {"default_tier":"AUTO","signals":["F2"],"final_tier":"HUMAN"},
  "result": "ok"
}
```

## 8. 验收断言

- 对全部 14 条样例（7 类 ×2）运行 HITL 判定：
  - 含 F 信号的样本 `final_tier == HUMAN` 必须 100%。
  - T5/T6/T7 全部样本 `final_tier == HUMAN` 必须 100%。
- 验证脚本：`eval_metrics.py` 中 `test_human_routing()`。
