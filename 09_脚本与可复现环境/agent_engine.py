# -*- coding: utf-8 -*-
"""
ITSM 工单 Agent 核心引擎（模拟/自测）
- 纯 Python 标准库，无第三方依赖
- 工具层：employee_lookup / kb_search / create_ticket / notify（MockToolRegistry）
- 能力：意图识别 / 多轮补全 / 字段自动填充 / 知识推荐 / HITL 三档 / 失败降级 / SLA 注入 / 审计留痕
- 数据全部来自 ../03_数据与模拟资产/*.json，无真实客户数据
"""
import json, os, re, time, uuid
from datetime import datetime, timedelta, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
DATA = os.path.join(ROOT, "03_数据与模拟资产")
TZ = timezone(timedelta(hours=8))


def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


def now():
    return datetime.now(TZ)


def ts(dt=None):
    return (dt or now()).isoformat(timespec="seconds")


# ---------------------------------------------------------------- 审计
class AuditLog:
    def __init__(self, path=None):
        self.path = path or os.path.join(BASE, "audit_log.jsonl")
        self.events = []
        # 启动时清空，保证单次运行可复现
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("")

    def emit(self, ticket_id, actor, action, payload=None, result="ok"):
        ev = {
            "ts": ts(), "ticket_id": ticket_id, "actor": actor,
            "action": action, "payload": payload or {}, "result": result,
        }
        self.events.append(ev)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return ev

    def for_ticket(self, ticket_id):
        return [e for e in self.events if e["ticket_id"] == ticket_id]


# ---------------------------------------------------------------- 模拟时钟
class SimClock:
    def __init__(self, base=None):
        self.t = base or now()

    def advance(self, minutes):
        self.t += timedelta(minutes=minutes)
        return self.t

    def now(self):
        return self.t


# ---------------------------------------------------------------- 工具层
class ToolError(Exception):
    pass


class MockToolRegistry:
    """四个工具的 Mock 实现 + 失败注入。替换为飞书/n8n 时只需改这里的 adapter。"""

    def __init__(self, audit, clock, fail_inject=None):
        self.audit = audit
        self.clock = clock
        self.fail_inject = fail_inject or set()   # e.g. {"kb_search", "create_ticket"}
        self.employees = _load("04_模拟员工.json")["employees"]
        self.articles = _load("05_知识库.json")["articles"]
        self.counter = {"employee_lookup": 0, "kb_search": 0, "create_ticket": 0, "notify": 0}
        self.success = {"employee_lookup": 0, "kb_search": 0, "create_ticket": 0, "notify": 0}

    def _call(self, tool, ticket_id, args, fn):
        self.counter[tool] += 1
        self.audit.emit(ticket_id, "AI", "tool.call", {"tool": tool, "args": args})
        if tool in self.fail_inject:
            self.audit.emit(ticket_id, "SYSTEM", "tool.error",
                            {"tool": tool, "reason": "注入失败(injected)"}, result="error")
            raise ToolError("%s injected failure" % tool)
        try:
            result = fn()
            self.success[tool] += 1
            self.audit.emit(ticket_id, "AI", "tool.result", {"tool": tool, "ok": True})
            return result
        except Exception as e:
            self.audit.emit(ticket_id, "SYSTEM", "tool.error",
                            {"tool": tool, "reason": str(e)}, result="error")
            raise ToolError(str(e))

    def employee_lookup(self, ticket_id, user_id=None, name=None):
        def fn():
            for e in self.employees:
                if (user_id and e["employee_id"] == user_id) or (name and e["name"] == name):
                    return e
            return None
        return self._call("employee_lookup", ticket_id,
                          {"user_id": user_id, "name": name}, fn)

    def kb_search(self, ticket_id, query, tags=None, top_k=3):
        def fn():
            q = query or ""
            scored = []
            for a in self.articles:
                s = 0.0
                for kw in a.get("keywords", []):
                    if kw in q:
                        s += 0.4
                for t in a.get("tags", []):
                    if t in q or (tags and t in tags):
                        s += 0.25
                # 标题逐字重合粗相似度
                overlap = sum(1 for ch in set(a["title"]) if ch in q)
                s += min(overlap * 0.03, 0.3)
                if s > 0:
                    scored.append((s, a))
            scored.sort(key=lambda x: -x[0])
            # 相似度阈值 0.5：低于阈值视为无命中（B3）
            scored = [(s, a) for s, a in scored if s >= 0.5]
            return [{"id": a["id"], "title": a["title"], "score": round(s, 3),
                     "content": a["content"]} for s, a in scored[:top_k]]
        return self._call("kb_search", ticket_id,
                          {"query": query, "tags": tags, "top_k": top_k}, fn)

    def create_ticket(self, ticket_id, fields):
        def fn():
            return {"ticket_id": fields.get("ticket_id") or ticket_id,
                    "status": "CREATED", "created_at": ts(self.clock.now())}
        return self._call("create_ticket", ticket_id, {"fields": fields}, fn)

    def notify(self, ticket_id, to, message, channel="mock"):
        def fn():
            return {"to": to, "channel": channel, "delivered": True,
                    "at": ts(self.clock.now())}
        return self._call("notify", ticket_id,
                          {"to": to, "message": message, "channel": channel}, fn)

    def retry(self, tool, ticket_id, kwargs, times=2):
        """B4：指数退避重试（模拟，不真实 sleep 1s/2s，仅记录）"""
        last = None
        for i in range(times + 1):
            if i > 0:
                self.audit.emit(ticket_id, "AI", "tool.retry",
                                {"tool": tool, "attempt": i, "backoff_sec": 2 ** (i - 1)})
            try:
                return getattr(self, tool)(ticket_id=ticket_id, **kwargs)
            except ToolError as e:
                last = e
        raise last


# ---------------------------------------------------------------- 意图与 HITL
KEYWORDS = {
    "access_grant": ["权限", "开通", "只读", "账号", "access", "Figma", "CRM", "进入", "加入"],
    "software_install": ["安装", "软件", "装个", "VS Code", "JetBrains", "授权", "IDE", "席位"],
    "network_issue": ["网络", "VPN", "连不上", "无线", "上网", "断网", "网又断", "WiFi", "网关"],
    "hardware_failure": ["蓝屏", "打印机", "卡纸", "硬件", "设备", "笔记本", "LAP-", "死机"],
    "data_export": ["导出", "全量", "批量", "供应商", "第三方", "手机号", "PII", "数据权限"],
    "prod_change": ["生产", "线上", "变更", "配置", "回滚", "下线", "发布", "CAB"],
    "security_incident": ["钓鱼", "异地登录", "账号异常", "泄露", "入侵", "安全事件", "改密", "不常见地点登录", "异常登录"],
}

FORCE_SIGNALS = {
    "F1": ["生产", "prod", "线上"],
    "F2": ["全量", "批量导出", "第三方", "供应商", "外部"],
    "F3": ["手机号", "身份证", "密码", "PII"],
    "F4": ["钓鱼", "异地登录", "账号异常", "泄露", "入侵", "不常见", "异常登录"],
    "F6": ["转人工", "找个人", "机器人听不懂", "人工"],
}

DEFAULT_TIER = {
    "access_grant": "AUTO", "software_install": "AUTO",
    "network_issue": "AUTO_AUDIT", "hardware_failure": "AUTO_AUDIT",
    "data_export": "HUMAN", "prod_change": "HUMAN", "security_incident": "HUMAN",
}
CAT_NAME = {
    "access_grant": "T1账号权限开通", "software_install": "T2软件安装申请",
    "network_issue": "T3网络故障报修", "hardware_failure": "T4设备硬件故障",
    "data_export": "T5数据批量导出/权限", "prod_change": "T6生产配置变更",
    "security_incident": "T7安全事件/账号异常",
}
PRIORITY = {"P1": 15, "P2": 30, "P3": 120, "P4": 480}
ASSIGNEE = {
    "access_grant": "IT服务台-账号组", "software_install": "IT服务台-终端组",
    "network_issue": "IT服务台-网络组", "hardware_failure": "IT服务台-终端组",
    "data_export": "数据安全组", "prod_change": "变更管理委员会(CAB)",
    "security_incident": "安全应急响应组(SOC)",
}

# 每类必填槽位（简化的演示字段）
REQUIRED = {
    "access_grant": ["applicant", "system_name", "permission_level"],
    "software_install": ["applicant", "software_name"],
    "network_issue": ["applicant", "symptom", "scope"],
    "hardware_failure": ["applicant", "asset_id", "symptom"],
    "data_export": ["applicant", "data_scope", "recipient"],
    "prod_change": ["applicant", "system_name", "change_content"],
    "security_incident": ["applicant", "incident_type"],
}


def classify(text):
    scores = {}
    for c, kws in KEYWORDS.items():
        scores[c] = sum(1 for k in kws if k in text)
    ranked = sorted(scores.items(), key=lambda x: -x[1])
    top, second = ranked[0], ranked[1]
    total = sum(scores.values()) or 1
    conf = round(top[1] / total, 3)
    ambiguous = (top[1] == second[1] and top[1] > 0) or conf < 0.6
    return {
        "category": top[0] if top[1] > 0 else None,
        "confidence": conf,
        "top2": [{"category": top[0], "score": top[1]}, {"category": second[0], "score": second[1]}],
        "ambiguous": ambiguous,
    }


def force_human_signals(text, category):
    hits = []
    for sid, kws in FORCE_SIGNALS.items():
        if any(k in text for k in kws):
            hits.append(sid)
    if category in ("data_export", "prod_change", "security_incident"):
        hits.append("F5")
    return sorted(set(hits))


def decide_tier(category, signals, dynamic=None):
    tier = DEFAULT_TIER.get(category, "AUTO_AUDIT")
    reason = "default"
    if signals:
        tier, reason = "HUMAN", "force_signal:" + ",".join(signals)
    elif dynamic in ("HUMAN", "AUTO_AUDIT"):
        tier, reason = dynamic, "dynamic_upgrade:" + str(dynamic)
    return tier, reason


# ---------------------------------------------------------------- Agent
class TicketAgent:
    def __init__(self, audit=None, clock=None, fail_inject=None, start_seq=1):
        self.audit = audit or AuditLog()
        self.clock = clock or SimClock()
        self.tools = MockToolRegistry(self.audit, self.clock, fail_inject)
        self.ticket_seq = start_seq

    def _tid(self):
        t = self.clock.now().strftime("%Y%m%d")
        tid = "TK-%s-%04d" % (t, self.ticket_seq)
        self.ticket_seq += 1
        return tid

    def run(self, text, user_id=None, name=None,
            confirm="approve", approval="approved",
            corrected_slots=None, advance_minutes=0):
        """
        完整跑一条工单。返回轨迹 dict。
        confirm: 'approve'|'reject'  (AUTO_AUDIT 的 CONFIRM)
        approval: 'approved'|'rejected' (HUMAN 的 APPROVAL)
        corrected_slots: 补全轮提供的槽位 dict
        advance_minutes: 注入时钟推进分钟数（验证 SLA）
        """
        trace = {"steps": [], "signals": [], "tier": None, "final_state": None}
        tid = self._tid()

        def step(state, executor, note, extra=None):
            rec = {"state": state, "executor": executor, "note": note}
            if extra:
                rec.update(extra)
            trace["steps"].append(rec)
            self.audit.emit(tid, executor, "state.transition",
                            {"state": state, "note": note})

        # NEW
        step("NEW", "AI", "接收用户表述", {"text": text})
        fields = {"ticket_id": tid, "source": "模拟会话", "raw_text": text}

        # CLASSIFYING
        cls = classify(text)
        step("CLASSIFYING", "AI", "分类与置信度", cls)

        # 强制信号扫描（含 F5 按分类）；高风险信号优先定类，避免被通用词"权限"带走
        signals = force_human_signals(text, cls["category"])
        if "F4" in signals:
            cls["category"] = "security_incident"
        elif "F2" in signals or "F3" in signals:
            cls["category"] = "data_export"
        elif "F1" in signals:
            cls["category"] = "prod_change"
        fields["category"] = cls["category"]
        trace["signals"] = signals
        self.audit.emit(tid, "AI", "security.signal_scan", {"hits": signals})

        # 意图模糊：先查一次知识辅助判定；知识无命中 → B3 降级转人工（HUMAN）
        pre_kb = []
        if cls["ambiguous"] and not signals:
            try:
                pre_kb = self.tools.retry("kb_search", tid, {"query": text})
            except ToolError:
                pre_kb = []
            if not pre_kb:
                step("KNOWLEDGE_MISS", "AI", "B3 知识无命中（意图模糊）")
                step("HUMAN_REVIEW", "HUMAN", "B3 降级转人工")
                trace.update({"ticket_id": tid, "fields": fields, "final_state": "HUMAN_REVIEW",
                              "tier": "HUMAN", "kb_hits": []})
                return trace
            step("CLARIFYING", "HUMAN", "B2 意图模糊，用户确认 Top2")
            trace.update({"ticket_id": tid, "fields": fields, "final_state": "CLARIFYING",
                          "tier": "AUTO_AUDIT", "kb_hits": pre_kb})
            return trace

        # employee_lookup（补 applicant）
        emp = None
        try:
            emp = self.tools.retry("employee_lookup", tid,
                                   {"user_id": user_id, "name": name})
        except ToolError:
            step("DEGRADED", "AI", "B4 员工查询失败→离线草稿")
        if emp:
            fields["applicant"] = {"name": emp["name"], "employee_id": emp["employee_id"],
                                   "dept": emp["dept"], "level": emp["level"]}
            fields["location"] = emp["location"]

        # SLOT_FILLING
        required = REQUIRED.get(cls["category"], [])
        slots = dict(corrected_slots or {})
        # 从文本粗抽槽位（演示：用关键词命中填充）
        text_slots = self._extract_slots(text)
        for k, v in text_slots.items():
            slots.setdefault(k, v)
        missing = [s for s in required if s not in slots and s != "applicant"]
        if "applicant" in required and not emp:
            missing.insert(0, "applicant")
        fields["slots"] = slots
        if missing:
            step("SLOT_FILLING", "AI", "多轮补全", {"missing": missing, "provided": slots})
            if corrected_slots is None:
                # 演示默认：AI 追问后仍缺 → 转人工补录（可用 corrected_slots 补齐）
                # 若有强制信号，档位仍须 HUMAN（高风险不可被槽位缺失掩盖）
                early_tier, _ = decide_tier(cls["category"], signals, dynamic="AUTO_AUDIT")
                step("HUMAN_REVIEW", "HUMAN", "B1 槽位缺失，转人工补录", {"missing": missing})
                trace.update({"ticket_id": tid, "fields": fields,
                              "final_state": "HUMAN_REVIEW", "tier": early_tier})
                return trace
        else:
            step("SLOT_FILLING", "AI", "槽位齐全", {"slots": slots})

        # RECOMMENDING（kb_search）
        kb_hits = []
        try:
            kb_hits = self.tools.retry("kb_search", tid, {"query": text, "tags": list(slots.values())})
        except ToolError:
            step("TOOL_RETRY", "AI", "B4 知识检索失败")
        if kb_hits:
            fields["article_refs"] = [h["id"] for h in kb_hits[:3]]
            step("RECOMMENDING", "AI", "知识推荐命中", {"articles": [h["id"] for h in kb_hits[:3]]})
        else:
            step("KNOWLEDGE_MISS", "AI", "B3 知识无命中")
            step("HUMAN_REVIEW", "HUMAN", "B3 降级转人工")
            trace.update({"ticket_id": tid, "fields": fields, "final_state": "HUMAN_REVIEW",
                          "tier": "HUMAN", "kb_hits": kb_hits})
            return trace

        # VALIDATING
        tier, reason = decide_tier(cls["category"], signals)
        fields["hitl_tier"] = tier
        fields["risk_level"] = "high" if tier == "HUMAN" else ("medium" if tier == "AUTO_AUDIT" else "low")
        fields["priority"] = "P1" if cls["category"] == "security_incident" else ("P2" if tier == "HUMAN" else "P3")
        fields["assignee_group"] = ASSIGNEE.get(cls["category"], "IT服务台")
        # SLA due
        resp = PRIORITY[fields["priority"]]
        fields["sla_due"] = ts(self.clock.now() + timedelta(minutes=resp))
        step("VALIDATING", "AI", "HITL 档位判定", {"tier": tier, "reason": reason})
        self.audit.emit(tid, "AI", "ticket.hitl_decision",
                        {"default": DEFAULT_TIER.get(cls["category"]),
                         "signals": signals, "final": tier, "reason": reason})

        # 审批/确认分支
        executed = False
        if tier == "HUMAN":
            step("APPROVAL", "HUMAN", "高风险强制审批")
            self.audit.emit(tid, "HUMAN", "ticket.approval_request",
                            {"approver_group": fields["assignee_group"]})
            if approval == "rejected":
                step("SLOT_FILLING", "HUMAN", "B6 审批驳回，返回补全")
                trace.update({"ticket_id": tid, "fields": fields, "final_state": "SLOT_FILLING",
                              "tier": tier, "kb_hits": kb_hits, "approval": "rejected"})
                return trace
            self.audit.emit(tid, "E1128", "ticket.approved", {"decision": approval})
            step("HUMAN_REVIEW", "HUMAN", "高风险人工决策：同意执行")
        elif tier == "AUTO_AUDIT":
            step("CONFIRM", "HUMAN", "低风险自动：执行前确认")
            if confirm == "reject":
                step("HUMAN_REVIEW", "HUMAN", "B7 用户否定建议")
                trace.update({"ticket_id": tid, "fields": fields, "final_state": "HUMAN_REVIEW",
                              "tier": tier, "kb_hits": kb_hits, "user_confirm": "reject"})
                return trace
            self.audit.emit(tid, "H360", "ticket.confirmed", {"decision": confirm})

        # EXECUTING
        if advance_minutes > 0:
            self.clock.advance(advance_minutes)
        step("EXECUTING", "AI", "建单并通知")
        try:
            created = self.tools.retry("create_ticket", tid, {"fields": fields})
            self.audit.emit(tid, "AI", "ticket.created", {"ticket_id": created["ticket_id"]})
        except ToolError:
            step("DEGRADED", "AI", "B4 建单失败→离线草稿")
            trace.update({"ticket_id": tid, "fields": fields, "final_state": "DEGRADED",
                          "tier": tier, "kb_hits": kb_hits})
            return trace
        try:
            self.tools.retry("notify", tid, {
                "to": fields["assignee_group"],
                "message": "新工单 %s：%s" % (tid, CAT_NAME.get(cls["category"], "工单")),
            })
        except ToolError:
            step("EXECUTING", "AI", "B4 通知失败（不阻断建单，仅告警）")

        # SLA（注入时钟）
        now_t = self.clock.now()
        due = datetime.fromisoformat(fields["sla_due"])
        if now_t > due:
            step("SLA_WARN", "AI", "B5 SLA 预警")
            step("SLA_ESCALATED", "HUMAN", "B5 SLA 超时升级")
            self.audit.emit(tid, "AI", "sla.timeout", {"due": fields["sla_due"], "now": ts(now_t)})
            final = "SLA_ESCALATED"
        else:
            step("RESOLVED", "HUMAN", "处理完成，人工确认解决")
            step("CLOSED", "AI", "归档+审计留痕")
            self.audit.emit(tid, "AI", "ticket.closed", {})
            final = "CLOSED"

        executed = True
        trace.update({"ticket_id": tid, "fields": fields, "final_state": final,
                      "tier": tier, "kb_hits": kb_hits, "executed": executed})
        return trace

    def _extract_slots(self, text):
        s = {}
        m = re.search(r"(LAP-\d+|PRN-[\w-]+)", text)
        if m: s["asset_id"] = m.group(1)
        for sys in ["CRM", "Figma", "VS Code", "JetBrains", "ERP", "订单服务", "支付接口"]:
            if sys in text: s["system_name"] = sys
        for lvl in ["只读", "编辑", "管理员"]:
            if lvl in text: s["permission_level"] = lvl
        if "多人" in text or "整层" in text or "整个" in text: s["scope"] = "多人"
        elif "VPN" in text or "连不上" in text or "上不了网" in text: s["scope"] = "单人"
        if "异地登录" in text and "钓鱼" in text: s["incident_type"] = "钓鱼邮件+账号异地登录"
        elif "异地登录" in text or "账号异常" in text: s["incident_type"] = "账号异常登录"
        if "全量" in text or "导出" in text: s["data_scope"] = "全量数据"
        if "供应商" in text or "第三方" in text or "外部" in text: s["recipient"] = "外部"
        if "蓝屏" in text: s["symptom"] = "反复蓝屏"
        if "卡纸" in text: s["symptom"] = "卡纸"
        if "连不上" in text or "VPN" in text: s["symptom"] = "VPN连接失败"
        if "上不了网" in text or "无线" in text: s["symptom"] = "无线中断"
        if "超时" in text or "配置" in text or "下线" in text: s["change_content"] = "配置变更"
        if "安装" in text or "装个" in text:
            for sw in ["VS Code", "JetBrains"]:
                if sw in text: s["software_name"] = sw
        return s


if __name__ == "__main__":
    a = TicketAgent()
    r = a.run("我是张伟，想开一下 CRM 系统的只读权限，做报表用。", user_id="E1024")
    print(json.dumps(r, ensure_ascii=False, indent=2))
