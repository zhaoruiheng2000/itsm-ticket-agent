# ITSM 工单 Agent 与 AI 工作流人机协同

> 面试作品 Demo：**自然语言提单 → 意图识别 → 多轮补全 → 字段填充 → 知识推荐 → 审批流转 → HITL 三档 → 失败降级 → 建单留痕**。
> 全部为模拟/自测数据，无真实客户数据、无真实员工信息。

## 一句话价值

解决工单场景里「什么能 AI 自动、什么必须人决策」的问题：低风险自动执行，高风险 100% 转人工，全链路可审计、可复现。

## 核心能力

| 能力 | 说明 |
|---|---|
| 意图识别 | 7 类工单（T1–T7）+ 置信度 + F1–F6 强制信号扫描 |
| 多轮补全 | 必填槽位一次问一个，≤3 轮，超限转人工 |
| 字段填充 | applicant/dept/assignee_group/priority/sla_due 自动填，记录来源 |
| 知识推荐 | kb_search 相似度阈值 0.5，无命中禁止编造并降级 |
| HITL 三档 | AUTO / AUTO_AUDIT / HUMAN，强制信号不可被自动档覆盖 |
| 审批流转 | AP-LOW / AP-MID / AP-HIGH 三套模板，驳回回补全 |
| 失败降级 | B1–B8 异常分支：槽位缺失/意图模糊/知识无命中/工具失败/SLA超时/审批驳回/用户否定/权限不足 |
| 审计留痕 | 每条事件带 actor（AI/HUMAN/user_id）、action、payload、result |

## 状态机

17 状态 / 27 迁移，显式区分 **AI 执行节点**（蓝）与 **人决策节点**（红）。
主链路：`NEW → CLASSIFYING → SLOT_FILLING → RECOMMENDING → VALIDATING → [档位分支] → EXECUTING → RESOLVED → CLOSED`

```mermaid
stateDiagram-v2
    [*] --> NEW
    NEW --> CLASSIFYING: AI
    CLASSIFYING --> SLOT_FILLING: AI
    SLOT_FILLING --> RECOMMENDING: AI
    RECOMMENDING --> VALIDATING: AI
    VALIDATING --> EXECUTING: AUTO
    VALIDATING --> CONFIRM: AUTO_AUDIT
    VALIDATING --> APPROVAL: HUMAN
    CONFIRM --> EXECUTING: 人确认
    APPROVAL --> EXECUTING: 人批准
    APPROVAL --> SLOT_FILLING: 驳回
    EXECUTING --> RESOLVED: 人确认
    RESOLVED --> CLOSED: AI
```

完整图见 `02_流程图与状态机/状态机图.svg`。

## 指标（模拟/自测）

| 指标 | 结果 | 验证方式 |
|---|---|---|
| 填单准确率 | 100.0% | eval_metrics.py 逐字段比对 |
| 采纳率 | 63.6% | 未修改建议数/总建议数 |
| 转人工率 | 63.6% | 状态机日志计数 |
| 平均处理时长 | 25.3 min | 模拟时钟注入 |
| 工具调用成功率 | 95.1% | Mock 日志 58/61（含 3 次注入失败） |
| **高风险转人工率** | **100.0%** | F1–F6 样本断言 |
| 用例通过率 | 100.0%（22/22） | eval_metrics.py |

> 采纳率下降、时长上升是 HITL 保守化的预期结果；填单准确率 100% 基于 22 条小样本，存在过拟合风险，面试须主动说明。

## 快速开始（PowerShell）

```powershell
cd "09_脚本与可复现环境"

# 1) 端到端 Demo：8 场景 + 审计留痕
python -X utf8 demo_run.py

# 2) 评测：22 样本 + 5 指标
python -X utf8 eval_metrics.py

# 3) 启动本地 Mock API（另开终端），然后浏览器打开 04_原型与Demo/index.html
python -X utf8 mock_api.py
```

- 环境：Python 3.10+，**零第三方依赖**（纯标准库 `http.server/json/sqlite3/threading`）。
- 中文输出需加 `-X utf8`。

## 目录结构

```
00_前置准备与索引/   报告、人工待办、产物索引
01_PRD与业务方案/    PRD、HITL规则表、审计留痕样例
02_流程图与状态机/   状态机说明、SVG、mmd
03_数据与模拟资产/   7类工单、异常、SLA、员工、知识库、审批流、状态机（JSON）
04_原型与Demo/       可点 HTML 原型
05_评测集与badcase/  评测集、badcase表、优化前后对比
06_指标看板与复盘/   指标看板 HTML、复盘报告
07_录屏脚本与演示物料/ 3分钟分镜脚本
08_简历写法与面试考点/ 简历写法、8考点卡
09_脚本与可复现环境/ 核心引擎、Demo、评测、Mock API、README
```

## 验收状态

- ✅ AC1 一条工单创建→转人工→关闭完整跑通并留痕（T7 场景 24 条审计事件）
- ✅ AC2 高风险必须转人工（100%）
- ✅ AC5 指标注明模拟/自测来源与验证方式
- ✅ AC6 不接真实客户数据、不跨项目写入

## 合规声明

- 无真实客户数据；员工/知识库/工单均为模拟构造。
- 外部平台（飞书/钉钉/企微/n8n）仅接口抽象，未接真实租户，因无 OAuth 授权与测试租户。
- 密钥只查存在性，未读取或记录任何明文。


---

## 许可证与项目说明

本项目为个人作品集 / 演示项目，仅用于求职展示与学习交流，不代表真实上线系统或真实业务效果；除特别注明外，数据均为模拟数据或公开样本。

本仓库原创代码与文档采用 [MIT License](LICENSE)。文中涉及的第三方平台、商标、数据集及其他素材归其各自权利人所有，本项目与它们无关联或背书关系。
