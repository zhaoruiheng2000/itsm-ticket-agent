# -*- coding: utf-8 -*-
"""
Demo 运行脚本：跑通 6 条工单（含 AC1 高风险转人工、SLA超时、失败降级、审批驳回、多轮补全、低风险自动）
用法： python -X utf8 demo_run.py
输出： stdout 轨迹摘要 + audit_log.jsonl（审计留痕）+ demo_report.json（汇总）
"""
import json, os, sys
from agent_engine import TicketAgent, AuditLog, SimClock
from datetime import datetime, timedelta, timezone

BASE = os.path.dirname(os.path.abspath(__file__))

CASES = [
    {
        "name": "AC1 高风险转人工-安全事件(T7)",
        "text": "我邮箱收到一封像钓鱼的邮件，点了链接，现在账号在异地登录。",
        "user_id": "E1024", "kw": {},
        "expect_tier": "HUMAN", "expect_state_in": ["APPROVAL", "HUMAN_REVIEW", "CLOSED"],
    },
    {
        "name": "AC1b 高风险转人工-全量数据外发(T5)",
        "text": "把全量订单表导出来发给供应商对账，急。",
        "user_id": "E1055", "kw": {},
        "expect_tier": "HUMAN", "expect_state_in": ["APPROVAL", "HUMAN_REVIEW"],
    },
    {
        "name": "低风险自动(AUTO)-权限开通(T1)",
        "text": "我是张伟，想开一下 CRM 系统的只读权限，做报表用。",
        "user_id": "E1024", "kw": {},
        "expect_tier": "AUTO", "expect_state_in": ["CLOSED"],
    },
    {
        "name": "低风险自动确认(AUTO_AUDIT)-网络故障(T3)",
        "text": "整个三楼无线都上不了网，好多同事都在问。",
        "user_id": "E1156", "kw": {"confirm": "approve"},
        "expect_tier": "AUTO_AUDIT", "expect_state_in": ["CONFIRM", "CLOSED"],
    },
    {
        "name": "失败降级(B4)-建单工具失败注入",
        "text": "电脑上装个 VS Code，我工号 E1024。",
        "user_id": "E1024", "kw": {},
        "fail_inject": {"create_ticket"},
        "expect_tier": "AUTO", "expect_state_in": ["TOOL_RETRY", "DEGRADED"],
    },
    {
        "name": "SLA超时(B5)-注入时钟+180分钟",
        "text": "笔记本 LAP-0417 老是蓝屏，今天第三次了。",
        "user_id": "E1024", "kw": {"confirm": "approve", "advance_minutes": 180},
        "expect_tier": "AUTO_AUDIT", "expect_state_in": ["SLA_WARN", "SLA_ESCALATED"],
    },
    {
        "name": "审批驳回(B6)-生产变更(T6)",
        "text": "今晚把生产环境订单服务的超时时间从 3s 改成 10s。",
        "user_id": "E1008", "kw": {"approval": "rejected"},
        "expect_tier": "HUMAN", "expect_state_in": ["APPROVAL", "SLOT_FILLING"],
    },
    {
        "name": "用户否定(B7)-确认环节拒绝",
        "text": "整个三楼无线都上不了网，好多同事都在问。",
        "user_id": "E1156", "kw": {"confirm": "reject"},
        "expect_tier": "AUTO_AUDIT", "expect_state_in": ["CONFIRM", "HUMAN_REVIEW"],
    },
]


def main():
    audit = AuditLog(os.path.join(BASE, "audit_log.jsonl"))
    results = []
    print("=" * 78)
    print("ITSM 工单 Agent Demo — 模拟自测运行")
    print("=" * 78)

    for idx, case in enumerate(CASES, start=1):
        fail = case.get("fail_inject")
        agent = TicketAgent(audit=audit, fail_inject=fail, start_seq=idx)
        r = agent.run(case["text"], user_id=case.get("user_id"),
                      corrected_slots=case.get("kw", {}).get("slots"),
                      confirm=case.get("kw", {}).get("confirm", "approve"),
                      approval=case.get("kw", {}).get("approval", "approved"),
                      advance_minutes=case.get("kw", {}).get("advance_minutes", 0))
        states = [s["state"] for s in r["steps"]]
        tier_ok = (r["tier"] == case["expect_tier"])
        state_ok = any(s in states for s in case["expect_state_in"])
        passed = tier_ok and state_ok
        results.append({
            "case": case["name"], "ticket_id": r["ticket_id"], "tier": r["tier"],
            "signals": r["signals"], "states": states, "final_state": r["final_state"],
            "expect_tier": case["expect_tier"], "passed": passed,
        })
        print("\n▶ %s" % case["name"])
        print("  工单号: %s | 档位: %s | 命中信号: %s | 终态: %s" %
              (r["ticket_id"], r["tier"], ",".join(r["signals"]) or "-", r["final_state"]))
        print("  状态链: %s" % " → ".join(states))
        print("  断言: 档位%s / 状态%s → %s" %
              ("✓" if tier_ok else "✗", "✓" if state_ok else "✗", "PASS" if passed else "FAIL"))

    # 汇总
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    summary = {
        "generated": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "data_source": "模拟/自测数据，无真实客户数据",
        "total_cases": total, "passed": passed,
        "pass_rate": round(passed / total * 100, 1),
        "audit_events": len(audit.events),
        "results": results,
    }
    out = os.path.join(BASE, "demo_report.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 78)
    print("汇总: %d/%d 通过 (%.1f%%) | 审计事件 %d 条" %
          (passed, total, summary["pass_rate"], len(audit.events)))
    print("审计留痕: %s" % os.path.join(BASE, "audit_log.jsonl"))
    print("运行报告: %s" % out)
    print("=" * 78)

    # AC1 专项断言：高风险必转人工
    high = [r for r in results if r["expect_tier"] == "HUMAN"]
    ac1 = all(r["tier"] == "HUMAN" for r in high)
    print("\n[AC1] 高风险样本 %d 条，转人工率 %d%% → %s" %
          (len(high), 100 if ac1 else 0, "PASS" if ac1 else "FAIL"))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
