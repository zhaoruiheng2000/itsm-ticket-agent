# -*- coding: utf-8 -*-
"""
本地 Mock API 服务（标准库 http.server）
提供四个工具端点 + Agent 运行端点。供 HTML 原型 fetch 调用。
启动： python -X utf8 mock_api.py    默认 http://127.0.0.1:8765
接口：
  GET  /health
  POST / employee_lookup   {"user_id":...}
  POST / kb_search         {"query":...}
  POST / create_ticket     {"fields":{...}}
  POST / notify            {"to":...,"message":...}
  POST / run               {"text":...,"user_id":...,"confirm":...,"approval":...}
"""
import json, os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from agent_engine import TicketAgent, AuditLog, SimClock

BASE = os.path.dirname(os.path.abspath(__file__))
PORT = 8765
_audit = AuditLog(os.path.join(BASE, "audit_log_http.jsonl"))
_agent = TicketAgent(audit=_audit)
_seq = 1


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(200, {})

    def do_GET(self):
        if self.path.startswith("/health"):
            self._send(200, {"status": "ok", "service": "itsm-mock-api", "port": PORT})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        global _seq
        path = self.path.rstrip("/") or "/"
        length = int(self.headers.get("Content-Length", 0))
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return self._send(400, {"error": "invalid json"})
        try:
            tid = "TK-HTTP-%04d" % _seq
            if path == "/employee_lookup":
                return self._send(200, {"ok": True, "data": _agent.tools.employee_lookup(
                    tid, user_id=data.get("user_id"), name=data.get("name"))})
            if path == "/kb_search":
                return self._send(200, {"ok": True, "data": _agent.tools.kb_search(
                    tid, query=data.get("query", ""), tags=data.get("tags"))})
            if path == "/create_ticket":
                return self._send(200, {"ok": True, "data": _agent.tools.create_ticket(
                    tid, data.get("fields", {}))})
            if path == "/notify":
                return self._send(200, {"ok": True, "data": _agent.tools.notify(
                    tid, data.get("to", ""), data.get("message", ""), data.get("channel", "mock"))})
            if path == "/run":
                agent = TicketAgent(audit=_audit, start_seq=_seq)
                _seq += 1
                r = agent.run(
                    data.get("text", ""), user_id=data.get("user_id"),
                    corrected_slots=data.get("slots"),
                    confirm=data.get("confirm", "approve"),
                    approval=data.get("approval", "approved"),
                    advance_minutes=data.get("advance_minutes", 0),
                )
                return self._send(200, {"ok": True, "data": r,
                                        "audit_count": len(_audit.events)})
            return self._send(404, {"error": "not found"})
        except Exception as e:
            return self._send(500, {"ok": False, "error": str(e)})


if __name__ == "__main__":
    print("Mock API running at http://127.0.0.1:%d" % PORT)
    print("GET /health  |  POST /run  |  POST /employee_lookup /kb_search /create_ticket /notify")
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    srv.serve_forever()
