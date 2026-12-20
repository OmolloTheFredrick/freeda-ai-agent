"""The question bridge: a headless run's form-cancel is answered by the card.

Run with the project venv:  .venv/bin/python test_opencode_permissions.py

``opencode run`` cannot show OpenCode's ``question`` tool, so it cancels the
form with ``DELETE /api/session/{sid}/form/{fid}?message=...``. Stands up a
fake upstream server and points a :class:`opencode_permissions.PermissionProxy`
at it, then checks that the cancel is held while the card is asked and replaced
by ``POST .../form/{fid}/reply`` carrying the user's answer -- and that a skip,
a non-question form, or no UI forwards the cancel unchanged.
"""
from __future__ import annotations
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))

import base64
import http.client
import json
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from freeda_app.runtime import approvals
from freeda_app.runtime import opencode_permissions

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail!r}"))
    if not cond:
        FAILURES.append(name)


SID = "ses_test_form"
FID = "frm_test_1"
FORM = {
    "id": FID,
    "sessionID": SID,
    "title": "Questions",
    "metadata": {"kind": "question", "tool": {"messageID": "msg_1", "id": "call_1"}},
    "fields": [
        {
            "key": "q0",
            "title": "Fruit choice",
            "description": "Which fruit do you want?",
            "type": "string",
            "options": [
                {"value": "Apple", "label": "Apple", "description": "a red one"},
                {"value": "Banana", "label": "Banana", "description": "a yellow one"},
            ],
            "custom": True,
        }
    ],
}


class Upstream:
    """Fake OpenCode server that serves one pending question form."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, bytes]] = []
        self.form = json.loads(json.dumps(FORM))
        self.lock = threading.Lock()
        upstream = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):  # silence the access log
                return

            def _handle(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length > 0 else b""
                path = self.path
                with upstream.lock:
                    upstream.requests.append((self.command, path, body))
                if self.command == "GET" and path == f"/api/session/{SID}/form/{FID}":
                    payload = json.dumps({"data": upstream.form}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST = do_DELETE = do_PUT = do_PATCH = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def calls(self, method: str) -> list[tuple[str, bytes]]:
        with self.lock:
            return [(path, body) for (m, path, body) in self.requests if m == method]

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class Card:
    """Stand-in for the workspace card: records the payload and answers it."""

    def __init__(self, approved: bool = True, answers: dict | None = None) -> None:
        self.approved = approved
        self.answers = answers or {}
        self.seen: list[dict] = []

    def __call__(self, payload: dict) -> bool:
        self.seen.append(payload)
        approvals.resolve(str(payload.get("id") or ""), self.approved,
                          answers=self.answers)
        return True


def proxy_request(proxy, method: str, path: str) -> tuple[int, bytes]:
    parts = urllib.parse.urlsplit(proxy.url)
    conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=15)
    token = base64.b64encode(f"opencode:{proxy.password}".encode("utf-8")).decode("ascii")
    try:
        conn.request(method, path, headers={"Authorization": f"Basic {token}"})
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def make_proxy(upstream: Upstream):
    return opencode_permissions.PermissionProxy(
        upstream.url, {}, on_log=lambda *_: None, on_notice=lambda *_: None)


CANCEL = f"/api/session/{SID}/form/{FID}?message=This+non-interactive+run+cannot+ask"


print("=== the card answers the question ===")
up = Upstream()
proxy = make_proxy(up)
card = Card(True, {"q0": "Banana"})
approvals.set_sink(card)
try:
    status, _ = proxy_request(proxy, "DELETE", CANCEL)
finally:
    approvals.clear_sink(card)
check("answered: proxy returns 204 to the client", status == 204, status)
replies = up.calls("POST")
check("answered: one reply POST reached upstream", len(replies) == 1, replies)
sent = json.loads(replies[0][1].decode("utf-8")) if replies else {}
check("answered: reply carries the chosen value",
      sent == {"answer": {"q0": "Banana"}}, sent)
check("answered: card saw the question field",
      bool(card.seen) and card.seen[0]["fields"][0]["key"] == "q0", card.seen)
check("answered: the cancel DELETE was never forwarded",
      not up.calls("DELETE"), up.calls("DELETE"))
check("answered: waiting time was accounted for", proxy.asked == 1 and proxy.waited >= 0.0,
      (proxy.asked, proxy.waited))
proxy.close()
up.stop()


print("\n=== skipping (deny) forwards the cancel ===")
up = Upstream()
proxy = make_proxy(up)
card = Card(False)
approvals.set_sink(card)
try:
    status, _ = proxy_request(proxy, "DELETE", CANCEL)
finally:
    approvals.clear_sink(card)
check("skipped: proxy returns 204", status == 204, status)
check("skipped: the cancel DELETE was forwarded", bool(up.calls("DELETE")), up.calls("DELETE"))
check("skipped: no reply POST", not up.calls("POST"), up.calls("POST"))
proxy.close()
up.stop()


print("\n=== an approved-but-empty card also forwards the cancel ===")
up = Upstream()
proxy = make_proxy(up)
card = Card(True, {})
approvals.set_sink(card)
try:
    status, _ = proxy_request(proxy, "DELETE", CANCEL)
finally:
    approvals.clear_sink(card)
check("empty: cancel forwarded", bool(up.calls("DELETE")))
check("empty: no reply POST", not up.calls("POST"))
proxy.close()
up.stop()


print("\n=== a non-question form is left alone ===")
up = Upstream()
up.form["metadata"] = {"kind": "elicitation"}
proxy = make_proxy(up)
card = Card(True, {"q0": "Apple"})
approvals.set_sink(card)
try:
    status, _ = proxy_request(proxy, "DELETE", CANCEL)
finally:
    approvals.clear_sink(card)
check("non-question: cancel forwarded", bool(up.calls("DELETE")))
check("non-question: card not shown", not card.seen)
check("non-question: no reply POST", not up.calls("POST"))
proxy.close()
up.stop()


print("\n=== with no UI the cancel is forwarded (never blocked) ===")
up = Upstream()
proxy = make_proxy(up)
status, _ = proxy_request(proxy, "DELETE", CANCEL)
check("no-ui: cancel forwarded", bool(up.calls("DELETE")))
check("no-ui: no reply POST", not up.calls("POST"))
proxy.close()
up.stop()


print("\n=== card/payload shaping ===")
spec = opencode_permissions.question_card(FORM)
check("question_card: field titled from the question header",
      spec["fields"][0]["title"] == "Fruit choice")
check("question_card: options carried through",
      [o["value"] for o in spec["fields"][0]["options"]] == ["Apple", "Banana"])
check("question_card: card labels set",
      spec["approve_label"] == "Send answer" and spec["deny_label"] == "Skip", spec)
check("coerce_answers: plain string kept",
      opencode_permissions.coerce_answers(spec["fields"], {"q0": "Apple"}) == {"q0": "Apple"})
multi = [{"key": "m0", "type": "multiselect"}]
check("coerce_answers: multiselect stays a list",
      opencode_permissions.coerce_answers(multi, {"m0": ["a", "b"]}) == {"m0": ["a", "b"]})
check("coerce_answers: number coerced",
      opencode_permissions.coerce_answers([{"key": "n", "type": "integer"}], {"n": "7"}) == {"n": 7})
req = approvals.ApprovalRequest(kind="q", fields=[{"key": "q0", "title": "T"}])
check("ApprovalRequest.payload carries fields",
      req.payload()["fields"] == [{"key": "q0", "title": "T"}], req.payload())
decision = approvals.ApprovalDecision(True, "ok", "ui", "", {"q0": "Apple"})
check("ApprovalDecision carries answers", decision.answers == {"q0": "Apple"}, decision)


print()
if FAILURES:
    print(f"FAILURES: {len(FAILURES)} -> {FAILURES}")
    sys.exit(1)
print("FAILURES: none")
