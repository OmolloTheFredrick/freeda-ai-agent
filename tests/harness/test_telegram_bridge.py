"""The Telegram bridge: text turns, commands, auth and approval cards.

Run with the project venv:  .venv/bin/python test_telegram_bridge.py

Stands up a fake Telegram API on localhost and drives ``telegram_bridge``'s
update handlers with a canned model client, so the poll/dispatch/send path is
exercised without touching telegram.org. Unit checks cover the Markdown -> HTML
subset, chunking, the per-surface mode store and the surface registration.
"""
from __future__ import annotations
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))

import asyncio
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="tg-bridge-test-"))
os.environ["FREEDA_TELEGRAM_MODE_FILE"] = str(TMP / "telegram_mode.json")
os.environ["FREEDA_LIVE_TURN_FILE"] = str(TMP / "live_turn.json")
os.environ["FREEDA_HOME"] = str(TMP / "home")
os.environ.setdefault("TELEGRAM_ALLOWED_USER_ID", "8612431468")

import aiohttp  # noqa: E402

from freeda_app.runtime import approvals  # noqa: E402
from freeda_app.runtime import approval_relay  # noqa: E402
from freeda_app.runtime import live_turn  # noqa: E402
from freeda_app.bridges import mobile_bridge as mb  # noqa: E402
from freeda_app.shared import surface  # noqa: E402
from freeda_app.bridges import telegram_bridge as tb  # noqa: E402

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail!r}"))
    if not cond:
        FAILURES.append(name)


USER = sorted(tb.ALLOWED_USERS)[0]
CHAT = 555


class FakeTelegram:
    """Minimal stand-in for api.telegram.org; records every method call."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.lock = threading.Lock()
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b"{}"
                method = self.path.rsplit("/", 1)[-1]
                try:
                    params = json.loads(body.decode("utf-8") or "{}")
                except ValueError:
                    params = {}
                with server.lock:
                    server.calls.append((method, params))
                result = {"message_id": len(server.calls)}
                if method == "getMe":
                    result = {"id": 1, "username": "FreedaAI_bot"}
                elif method == "getUpdates":
                    result = []
                payload = json.dumps({"ok": True, "result": result}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def sent(self) -> list[dict]:
        with self.lock:
            return [p for (m, p) in self.calls if m == "sendMessage"]

    def call(self, method: str) -> list[dict]:
        with self.lock:
            return [p for (m, p) in self.calls if m == method]

    def reset(self) -> None:
        with self.lock:
            self.calls = []

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class FakeClient:
    def __init__(self, reply: str = "Hello from Freeda") -> None:
        self.reply = reply
        self.seen: list[tuple] = []

    def chat(self, messages, modes=None, on_event=None, principal=None):
        self.seen.append((messages, modes, principal))
        if on_event:
            on_event("text", {"text": self.reply})
        return {"choices": [{"message": {"content": self.reply}}],
                "route": "chat", "provider": "fake", "model": "fake-1"}

    def abort(self):
        return True


def message(text: str, user: str = USER, chat: int = CHAT) -> dict:
    return {"message_id": 9, "chat": {"id": chat},
            "from": {"id": int(user) if user.isdigit() else 0},
            "text": text}


def update(text: str, user: str = USER, chat: int = CHAT) -> dict:
    return {"update_id": 1, "message": message(text, user, chat)}


# ---------------------------------------------------------------------------
# Unit checks (no network)
# ---------------------------------------------------------------------------
print("=== Markdown -> Telegram HTML ===")
check("bold", tb.to_html("**hi**") == "<b>hi</b>", tb.to_html("**hi**"))
check("italic", tb.to_html("*hi*") == "<i>hi</i>", tb.to_html("*hi*"))
check("inline code", tb.to_html("`x`") == "<code>x</code>", tb.to_html("`x`"))
check("strike", tb.to_html("~~x~~") == "<s>x</s>", tb.to_html("~~x~~"))
check("link", tb.to_html("[a](https://b.c)") == '<a href="https://b.c">a</a>',
      tb.to_html("[a](https://b.c)"))
check("heading", tb.to_html("## Title") == "<b>Title</b>", tb.to_html("## Title"))
check("bullets become dots", tb.to_html("- one") == "• one", tb.to_html("- one"))
check("escaping", tb.to_html("a < b & c") == "a &lt; b &amp; c", tb.to_html("a < b & c"))
check("code fence", tb.to_html("```py\nx < y\n```") == "<pre>\nx &lt; y\n</pre>",
      tb.to_html("```py\nx < y\n```"))
check("code content not bolded", "<b>" not in tb.to_html("```\n**raw**\n```"),
      tb.to_html("```\n**raw**\n```"))
check("blockquote becomes a block",
      tb.to_html("> quoted\n> more") == "<blockquote>quoted\nmore</blockquote>",
      tb.to_html("> quoted\n> more"))
check("a link keeps balanced parens in its URL",
      tb.to_html("[a](https://b.c/d_(e))") == '<a href="https://b.c/d_(e)">a</a>',
      tb.to_html("[a](https://b.c/d_(e))"))
check("underscore italics",
      tb.to_html("_hi_ there") == "<i>hi</i> there", tb.to_html("_hi_ there"))
check("snake_case is not italic",
      tb.to_html("run snake_case_name") == "run snake_case_name",
      tb.to_html("run snake_case_name"))
check("a table becomes a bold header and bullets",
      tb.to_html("| a | b |\n|---|---|\n| 1 | 2 |") ==
      "<b>a · b</b>\n• 1 — 2",
      tb.to_html("| a | b |\n|---|---|\n| 1 | 2 |"))
check("a table cell's inline code is rendered, not left raw",
      tb.to_html("| c | d |\n|---|---|\n| `x` | y |") ==
      "<b>c · d</b>\n• <code>x</code> — y",
      tb.to_html("| c | d |\n|---|---|\n| `x` | y |"))
check("an hr is not mistaken for a table",
      tb.to_html("a\n\n---\n\nb") == "a\n\n---\n\nb",
      tb.to_html("a\n\n---\n\nb"))

print("\n=== chunking ===")
parts = tb.chunks("x" * 9000, limit=3800)
check("splits over the limit", [len(p) for p in parts] == [3800, 3800, 1400], [len(p) for p in parts])
check("respects a newline boundary", tb.chunks("a" * 10 + "\n" + "b" * 10, limit=12) == ["a" * 10, "b" * 10],
      tb.chunks("a" * 10 + "\n" + "b" * 10, limit=12))
check("empty input still yields one part", tb.chunks("", limit=10) == [""], tb.chunks("", limit=10))
check("short input is untouched", tb.chunks("hi", limit=10) == ["hi"], tb.chunks("hi", limit=10))

print("\n=== surface registration ===")
check("telegram label", surface.label_for("telegram") == "Freeda on Telegram", surface.label_for("telegram"))
check("telegram device name", surface.device_name("telegram") == "Freeda Telegram", surface.device_name("telegram"))
check("telegram busy name", surface.busy_name("telegram") == "Freeda on Telegram", surface.busy_name("telegram"))
check("approval_relay knows telegram",
      approval_relay.SURFACE_TELEGRAM == "telegram" and "telegram" in approval_relay.SURFACES,
      approval_relay.SURFACES)

print("\n=== mode store ===")
tb.set_telegram_mode("work")
check("mode persists", tb.telegram_mode() == "work", tb.telegram_mode())
try:
    tb.set_telegram_mode("nonsense")
    check("bad mode rejected", False, "no error")
except ValueError:
    check("bad mode rejected", True)
check("mode falls back to chat when unset", (tb.MODE_FILE.unlink(), tb.telegram_mode())[1] == "chat")

print("\n=== the shared turn core was factored out ===")
src = Path(mb.__file__).read_text()
check("run_turn is a coroutine", asyncio.iscoroutinefunction(mb.run_turn))
check("run_chat delegates to run_turn", "result = await run_turn(" in src)
check("run_chat no longer calls client.chat directly",
      "client.chat" not in src and src.count("active.chat") == 1,
      (src.count("client.chat"), src.count("active.chat")))

print("\n=== show_card fails safe with no loop ===")
tb._LOOP = None
tb._SESSION = None
check("no loop -> card not shown", tb.show_card({"id": "ap-x"}) is False)


# ---------------------------------------------------------------------------
# Live-ish checks against the fake Telegram API
# ---------------------------------------------------------------------------
async def drive(server: FakeTelegram) -> None:
    global CHAT
    tb.MODE_FILE.write_text("{}", encoding="utf-8")
    mb.client = FakeClient()

    async with aiohttp.ClientSession() as session:
        tb._SESSION = session
        tb._LOOP = asyncio.get_running_loop()

        print("=== a text message runs a turn and replies ===")
        server.reset()
        await tb._on_message(session, message("hello there"))
        sent = server.sent()
        check("one reply sent", len(sent) == 1, sent)
        check("reply carries the model text", "Hello from Freeda" in (sent[0]["text"] if sent else ""), sent)
        check("reply is HTML", sent and sent[0].get("parse_mode") == "HTML", sent)
        check("the turn ran on the telegram surface",
              live_turn.snapshot().get("source") == "telegram", live_turn.snapshot())
        check("last chat remembered", tb._LAST_CHAT == str(CHAT), tb._LAST_CHAT)
        check("the owner turn carries the owner principal",
              bool(mb.client.seen) and getattr(mb.client.seen[-1][2], "id", None) == "owner",
              mb.client.seen[-1][2] if mb.client.seen else None)
        check("the system prompt names who is on Telegram",
              "talking to" in mb.client.seen[-1][0][0]["content"],
              mb.client.seen[-1][0][0]["content"][-200:])

        print("\n=== live status names the step, not just typing ===")
        server.reset()
        status = tb._StatusMessage(session, CHAT)
        status.emit("status", {"phase": "tool", "label": "Reading a file"})
        for _ in range(40):
            await asyncio.sleep(0.05)
            if server.sent():
                break
        sent = server.sent()
        check("a status bubble names the step",
              bool(sent) and "Reading a file" in sent[0]["text"], sent)
        check("the status bubble is silent",
              bool(sent) and sent[0].get("disable_notification") is True, sent)
        await status.finish()
        check("the status bubble is removed",
              bool(server.call("deleteMessage")), server.calls)

        print("\n=== a terminal phase shows no status bubble ===")
        server.reset()
        done = tb._StatusMessage(session, CHAT)
        done.emit("status", {"phase": "complete", "label": "Completed"})
        await asyncio.sleep(0.8)
        check("a completed phase shows no bubble", server.sent() == [], server.sent())
        await done.finish()

        print("\n=== a direct identity question is answered exactly ===")
        server.reset()
        before = len(mb.client.seen)
        await tb._on_message(session, message("who am I?"))
        sent = server.sent()
        check("identity question gets a reply", bool(sent), sent)
        check("reply names the principal", sent and "Owner" in sent[0]["text"], sent)
        check("identity question does not call the model",
              len(mb.client.seen) == before, (before, len(mb.client.seen)))
        check("a longer request still reaches the model",
              mb._identity_reply(mb.client.seen[-1][2], "who am I and how do I deploy?") is None)

        print("\n=== a stranger is ignored ===")
        server.reset()
        await tb._on_message(session, message("hi", user="999"))
        check("no reply to an unknown user", server.sent() == [], server.sent())

        print("\n=== commands ===")
        server.reset()
        await tb._on_message(session, message("/mode"))
        check("/mode reports the current mode", "chat" in server.sent()[0]["text"], server.sent())
        server.reset()
        await tb._on_message(session, message("/mode work"))
        check("/mode sets the mode", "work" in server.sent()[0]["text"], server.sent())
        check("mode store updated", tb.telegram_mode() == "work", tb.telegram_mode())
        server.reset()
        await tb._on_message(session, message("/help"))
        check("/help replies", bool(server.sent()), server.sent())
        server.reset()
        await tb._on_message(session, message("/nope"))
        check("unknown command replies", "Unknown command" in server.sent()[0]["text"], server.sent())

        print("\n=== an approval card goes out with buttons and answers ===")
        server.reset()
        payload = {"id": "ap-7-123", "kind": "approval", "title": "Run this command?",
                   "message": "opencode wants to run rm", "code": "rm -rf x",
                   "question": "Allow?", "approve_label": "Run", "deny_label": "Reject",
                   "options": [{"id": "always", "label": "Always allow"}], "fields": []}
        tb.show_card(payload)
        for _ in range(20):
            await asyncio.sleep(0.02)
            if server.sent():
                break
        sent = server.sent()
        check("card sent", len(sent) == 1, sent)
        keyboard = (sent[0].get("reply_markup") or {}).get("inline_keyboard") if sent else None
        check("card has approve/deny buttons", keyboard and len(keyboard[0]) == 2, keyboard)
        check("card offers the extra option", keyboard and len(keyboard) == 2, keyboard)
        token = keyboard[0][0]["callback_data"] if keyboard else ""

        resolved: list[tuple] = []
        original = approvals.BROKER.resolve
        approvals.BROKER.resolve = lambda *a, **k: (resolved.append((a, k)), True)[1]
        try:
            server.reset()
            await tb._on_callback(session, {"id": "cb1", "from": {"id": int(USER)}, "data": token,
                                            "message": {"chat": {"id": CHAT}, "message_id": 3}})
        finally:
            approvals.BROKER.resolve = original
        check("button answers the broker", resolved and resolved[0][0][0] == "ap-7-123", resolved)
        check("button maps to approve",
              resolved and resolved[0][0][1] is True, resolved)
        check("callback acknowledged", bool(server.call("answerCallbackQuery")), server.calls)
        check("buttons cleared after answering", bool(server.call("editMessageReplyMarkup")), server.calls)

        print("\n=== a question form is declined, not left hanging ===")
        resolved.clear()
        approvals.BROKER.resolve = lambda *a, **k: (resolved.append((a, k)), True)[1]
        try:
            server.reset()
            tb.show_card({"id": "ap-9-1", "title": "Question", "fields": [{"key": "q0"}]})
            for _ in range(20):
                await asyncio.sleep(0.02)
                if server.sent():
                    break
        finally:
            approvals.BROKER.resolve = original
        check("form declined immediately", resolved and resolved[0][0][1] is False, resolved)
        check("form points at the desktop", server.sent() and "Desktop" in server.sent()[0]["text"],
              server.sent())


server = FakeTelegram()
tb._API = server.url
try:
    asyncio.run(drive(server))
finally:
    tb._SESSION = None
    tb._LOOP = None
    server.stop()

# ---------------------------------------------------------------------------
# Identity: with an access.toml, a Telegram id maps to a principal, and a
# second person gets a restricted role. An unmapped id is refused.
# ---------------------------------------------------------------------------
print("\n=== a second person maps to a principal ===")
import freeda_core.access as access  # noqa: E402
from freeda_core import policy  # noqa: E402

cfg_dir = TMP / "home" / "config"
cfg_dir.mkdir(parents=True, exist_ok=True)
(cfg_dir / "access.toml").write_text(
    "version = 1\n"
    "[roles.owner]\n"
    "modes = ['chat', 'plan', 'work', 'code']\nallow = ['*']\n"
    "memory_scopes = ['owner', 'all']\n"
    "[roles.friend]\n"
    "modes = ['chat']\nallow = ['identity_get', 'recall']\n"
    "deny = ['master_*', 'contacts_*', 'relationship_*']\n"
    "memory_scopes = ['all', 'role:friend']\n"
    "[[principals]]\nid = 'owner'\nname = 'Owner'\nrole = 'owner'\nkind = 'human'\n"
    "surfaces = ['desktop', 'telegram']\n"
    "[[principals]]\nid = 'friend-1'\nname = 'Guest'\nrole = 'friend'\nkind = 'human'\n"
    "surfaces = ['telegram']\n"
    "[surfaces.telegram.map]\n"
    f"'{USER}' = 'owner'\n"
    "'424242' = 'friend-1'\n",
    encoding="utf-8")
access.clear_cache()
owner_p = tb.principal_for(USER)
guest_p = tb.principal_for("424242")
check("the owner id maps to the owner principal",
      owner_p is not None and owner_p.id == "owner", owner_p)
check("a friend id maps to the friend principal",
      guest_p is not None and guest_p.id == "friend-1" and guest_p.role == "friend",
      guest_p)
check("an unmapped id is refused", tb.principal_for("999999") is None)
check("the friend's identity question names them",
      mb._identity_reply(guest_p, "who am I?") == "You're Guest (friend), here on Telegram.",
      mb._identity_reply(guest_p, "who am I?"))
check("the friend may chat but not read owner files",
      policy.decide("identity_get", mode="chat", principal=guest_p,
                    config=access.load_config()).allowed
      and not policy.decide("master_get", mode="chat", principal=guest_p,
                            config=access.load_config()).allowed)

# ---------------------------------------------------------------------------
# Regression: an in-place restart keeps the process environment (os.execv
# passes the parent's runtime env down), so a stale TELEGRAM_ALLOWED_USER_ID
# from the previous run is inherited. load_dotenv must override it from .env,
# or `.env` edits silently never take effect across `--restart`.
# ---------------------------------------------------------------------------
print("\n=== .env overrides a stale inherited environment (in-place restart) ===")
import shutil  # noqa: E402
import subprocess  # noqa: E402

env_dir = Path(tempfile.mkdtemp(prefix="tg-env-reload-"))
shutil.copy(Path(__file__).resolve().parents[2] / "app" / "freeda_app" / "bridges" / "telegram_bridge.py", env_dir / "telegram_bridge.py")
(env_dir / ".env").write_text("TELEGRAM_ALLOWED_USER_ID=111,222\n", encoding="utf-8")
stale = {**os.environ, "TELEGRAM_ALLOWED_USER_ID": "999"}
proc = subprocess.run(
    [sys.executable, "-c",
     "import telegram_bridge as t; print('RECORDS', sorted(t.ALLOWED_USERS))"],
    cwd=env_dir, env=stale, capture_output=True, text=True, timeout=30)
out = (proc.stdout + proc.stderr).strip()
check("stale env is overridden by .env on import",
      "['111', '222']" in out, out[-300:])

print()
if FAILURES:
    print(f"FAILURES: {len(FAILURES)} -> {FAILURES}")
    sys.exit(1)
print("FAILURES: none")
