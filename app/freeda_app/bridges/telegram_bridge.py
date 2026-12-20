"""Telegram bridge: chat with Freeda through ``@FreedaAI_bot``.

The bridge runs *inside* the mobile bridge process (see ``mobile_bridge.main``),
so one start brings up the phone socket, the local M-PESA API and Telegram
together. Updates are fetched with aiohttp long-polling -- no webhook, no public
URL -- so the bot only ever opens outbound connections.

Only the Telegram user ids in ``TELEGRAM_ALLOWED_USER_ID`` (comma separated) are
answered; every other message is logged and ignored. Telegram keeps its own
mode, stored next to the phone's in ``~/.freeda/telegram_mode.json``, and drives
Freeda through the bridge's own client and the shared ``run_turn`` core, so it
participates in the live-turn and approval machinery like the phone does.

Phase 1 covers text chat plus approve/deny cards. Multi-field question forms
(OpenCode's ``question`` tool) are answered as a cancel with a pointer to the
desktop; making them interactive is phase 2.
"""
from __future__ import annotations

import asyncio
import contextlib
import html
import itertools
import json
import os
import re
import time
from pathlib import Path

import aiohttp
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"), override=True)

_API = "https://api.telegram.org"
_POLL_TIMEOUT = 30
# Telegram caps a message at 4096 UTF-16 code units; leave room for markup and
# for astral characters that count twice.
_MAX_CHARS = 3800

TOKEN = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
BOT_USERNAME = (os.environ.get("TELEGRAM_BOT_USERNAME") or "").strip().lstrip("@")
ALLOWED_USERS = {u for u in re.split(r"[,\s]+", os.environ.get("TELEGRAM_ALLOWED_USER_ID") or "")
                 if u}
ALLOWED_CHAT = (os.environ.get("TELEGRAM_ALLOWED_CHAT_ID") or "").strip()
DEFAULT_MODE = (os.environ.get("TELEGRAM_MODE") or "chat").strip()
MODE_FILE = Path(os.environ.get("FREEDA_TELEGRAM_MODE_FILE")
                 or (Path.home() / ".freeda" / "telegram_mode.json"))

_SESSION: "aiohttp.ClientSession | None" = None
_LOOP: "asyncio.AbstractEventLoop | None" = None
_LAST_CHAT = ""
# The chat each principal last wrote from, so a concurrent turn's approval card
# goes back to the person it belongs to (not whoever messaged most recently).
_CHAT_BY_PRINCIPAL: dict[str, str] = {}
_CALLBACKS: dict[str, tuple[str, bool, str]] = {}
_CB_SEQ = itertools.count(1)

HELP = (
    "👋 I'm Freeda. Send me a message and I'll answer here.\n\n"
    "/mode <name> — chat, plan, work or code\n"
    "/status — current mode and whether I'm busy\n"
    "/help — this note"
)


class TelegramError(RuntimeError):
    """A Telegram API call came back with ``ok: false``."""


def log(*args) -> None:
    print(f"[telegram {time.strftime('%H:%M:%S')}]", *args, flush=True)


def enabled() -> bool:
    """True once a bot token and at least one allowed user are configured."""
    return bool(TOKEN and ALLOWED_USERS)


# ---------------------------------------------------------------------------
# Telegram's own mode, stored like the phone's
# ---------------------------------------------------------------------------
def _state() -> dict:
    try:
        data = json.loads(MODE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def _save_state(**changes) -> None:
    data = {**_state(), **changes}
    MODE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = MODE_FILE.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(MODE_FILE)


def telegram_mode(chat_id: str = "") -> str:
    from freeda_app.bridges import mobile_bridge as mb
    state = _state()
    mode = None
    if chat_id:
        mode = (state.get("modes") or {}).get(str(chat_id))
    if mode not in mb.phone_modes():
        mode = state.get("mode") or DEFAULT_MODE
    return mode if mode in mb.phone_modes() else "chat"


def set_telegram_mode(mode: str, chat_id: str = "") -> str:
    from freeda_app.bridges import mobile_bridge as mb
    mode = str(mode or "").lower()
    if mode not in mb.phone_modes():
        raise ValueError(f"unknown mode: {mode!r}")
    changes: dict = {"mode": mode}
    if chat_id:
        modes = dict(_state().get("modes") or {})
        modes[str(chat_id)] = mode
        changes["modes"] = modes
    _save_state(**changes)
    return mode


def apply_telegram_mode(mode: str, chat_id: str = "") -> str:
    """Freeda's own ``switch_mode``, landing on this Telegram chat."""
    mode = set_telegram_mode(mode, chat_id)
    log(f"mode -> {mode} (switched by Freeda)")
    return mode


def _principal_key(principal) -> str:
    """The state key for ``principal`` (owner/local/unset -> "owner")."""
    try:
        from freeda_core import access
        return access.principal_key(principal)
    except Exception:  # noqa: BLE001 - routing must never break a card
        return "owner"


def principal_for(user_id: str):
    """Resolve a Telegram sender id to a principal, or ``None`` if unmapped.

    With no ``access.toml`` this is owner-only compatibility mode: an
    allow-listed id is the owner. With a config, the id must appear under
    ``[surfaces.telegram.map]`` or it is rejected — exactly as the spec's
    resolution rule, and exactly as the allow-list rejects an unknown id.
    """
    try:
        from freeda_core import access

        return access.resolve_principal("telegram", {"user_id": str(user_id or "")})
    except PermissionError:
        return None
    except Exception as exc:  # noqa: BLE001 - never let identity crash the poller
        log(f"identity lookup failed for user {user_id}: {type(exc).__name__}: {exc}")
        return None


# ---------------------------------------------------------------------------
# Markdown -> the small HTML subset Telegram accepts
# ---------------------------------------------------------------------------
_CODE_SPAN = re.compile(r"`([^`\n]+)`")
_BOLD_STAR = re.compile(r"\*\*(.+?)\*\*")
_BOLD_UNDER = re.compile(r"__(.+?)__")
_ITALIC = re.compile(r"(?<![A-Za-z0-9*_])\*([^*\n]+)\*(?![A-Za-z0-9*_])")
_ITALIC_UNDER = re.compile(r"(?<![A-Za-z0-9_])_([^_\n]+)_(?![A-Za-z0-9_])")
_STRIKE = re.compile(r"~~(.+?)~~")
# A link whose URL may carry balanced parentheses, e.g. ``.../d_(e)``.
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^()\s]*(?:\([^()\s]*\)[^()\s]*)*)\)")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*)$")
_BLOCKQUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_FENCE = re.compile(r"^\s*(```+|~~~+)\s*([\w+-]*)\s*$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+")


def _inline(text: str) -> str:
    codes: list[str] = []

    def stash(match: "re.Match[str]") -> str:
        codes.append(html.escape(match.group(1)))
        return f"\x00{len(codes) - 1}\x00"

    text = _CODE_SPAN.sub(stash, text)
    text = html.escape(text)
    text = _BOLD_STAR.sub(r"<b>\1</b>", text)
    text = _BOLD_UNDER.sub(r"<b>\1</b>", text)
    text = _STRIKE.sub(r"<s>\1</s>", text)
    text = _ITALIC.sub(r"<i>\1</i>", text)
    text = _ITALIC_UNDER.sub(r"<i>\1</i>", text)
    text = _LINK.sub(r'<a href="\2">\1</a>', text)
    for index, code in enumerate(codes):
        text = text.replace(f"\x00{index}\x00", f"<code>{code}</code>")
    return text


def _is_table_separator(line: str) -> bool:
    s = line.strip()
    return "|" in s and "-" in s and set(s) <= set("|-: ")


def _split_row(line: str) -> list[str]:
    """The cells of one GFM table row (the outer pipes are optional)."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [cell.strip() for cell in s.split("|")]


def to_html(markdown: str) -> str:
    """Render a Markdown reply as the HTML subset Telegram renders.

    Telegram has no table markup, so a GFM table becomes a bold header line and
    one bullet per row rather than a wall of literal ``|`` and backticks.
    Unknown structures degrade to readable text rather than raising, so a
    malformed reply never blocks sending.
    """
    lines: list[str] = []
    in_code = False
    quote: list[str] = []
    raw = (markdown or "").split("\n")
    i = 0

    def flush_quote() -> None:
        if quote:
            lines.append("<blockquote>" + "\n".join(quote) + "</blockquote>")
            quote.clear()

    while i < len(raw):
        line = raw[i].rstrip()
        if _FENCE.match(line):
            flush_quote()
            lines.append("</pre>" if in_code else "<pre>")
            in_code = not in_code
            i += 1
            continue
        if in_code:
            lines.append(html.escape(line))
            i += 1
            continue
        # A GFM table: a header row followed by a |---|---| separator.
        if "|" in line and i + 1 < len(raw) and _is_table_separator(raw[i + 1]):
            flush_quote()
            header = _split_row(line)
            i += 2
            body: list[list[str]] = []
            while i < len(raw) and raw[i].strip() and "|" in raw[i]:
                body.append(_split_row(raw[i]))
                i += 1
            if any(cell for cell in header):
                lines.append("<b>" + " · ".join(_inline(c) for c in header) + "</b>")
            for row in body:
                lines.append("• " + " — ".join(_inline(c) for c in row))
            continue
        blockquote = _BLOCKQUOTE.match(line)
        if blockquote:
            quote.append(_inline(blockquote.group(1)))
            i += 1
            continue
        flush_quote()
        heading = _HEADING.match(line)
        if heading:
            lines.append("<b>" + _inline(heading.group(1)) + "</b>")
            i += 1
            continue
        lines.append(_BULLET.sub(r"\1• ", _inline(line)))
        i += 1
    flush_quote()
    if in_code:
        lines.append("</pre>")
    return "\n".join(lines)


def _strip_tags(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text or ""))


def chunks(text: str, limit: int = _MAX_CHARS) -> list[str]:
    """Split ``text`` into pieces no longer than ``limit``, preferring breaks."""
    text = text or ""
    parts: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut <= 0:
            cut = limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip("\n")
    if text or not parts:
        parts.append(text)
    return parts


# ---------------------------------------------------------------------------
# Telegram API
# ---------------------------------------------------------------------------
async def _api(session: aiohttp.ClientSession, method: str, *,
               _timeout: float = 60.0, **params):
    url = f"{_API}/bot{TOKEN}/{method}"
    try:
        async with session.post(url, json=params,
                                timeout=aiohttp.ClientTimeout(total=_timeout)) as resp:
            data = await resp.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        raise TelegramError(f"{method}: {exc}") from exc
    if not isinstance(data, dict) or not data.get("ok"):
        detail = data.get("description") if isinstance(data, dict) else data
        raise TelegramError(f"{method}: {detail}")
    return data.get("result")


async def _send(session: aiohttp.ClientSession, chat_id, text: str, *,
                keyboard=None, markup: bool = True) -> None:
    payload: dict = {"chat_id": chat_id, "text": text,
                     "disable_web_page_preview": True}
    if markup:
        payload["parse_mode"] = "HTML"
    if keyboard:
        payload["reply_markup"] = {"inline_keyboard": keyboard}
    await _api(session, "sendMessage", **payload)


async def _send_reply(session: aiohttp.ClientSession, chat_id, markdown: str) -> None:
    body = to_html(markdown) if markdown else "(no reply)"
    for part in chunks(body):
        try:
            await _send(session, chat_id, part, markup=True)
        except TelegramError as exc:
            log(f"HTML send failed ({exc}); resending as plain text")
            for piece in chunks(_strip_tags(part)):
                await _send(session, chat_id, piece, markup=False)


# ---------------------------------------------------------------------------
# Commands and turns
# ---------------------------------------------------------------------------
async def _on_command(session: aiohttp.ClientSession, chat_id, text: str) -> None:
    parts = text.split()
    command = parts[0].split("@")[0].lower()
    if command in ("/start", "/help"):
        await _send(session, chat_id, HELP)
    elif command == "/mode":
        chat = str(chat_id)
        if len(parts) < 2:
            await _send(session, chat_id,
                        f"Current mode: <b>{telegram_mode(chat)}</b>\n"
                        "Use /mode chat|plan|work|code")
            return
        try:
            set_telegram_mode(parts[1], chat)
        except ValueError:
            await _send(session, chat_id, "Unknown mode. Choose chat, plan, work or code.")
        else:
            await _send(session, chat_id,
                        f"Mode set to <b>{telegram_mode(chat)}</b>.")
    elif command == "/status":
        from freeda_app.bridges import mobile_bridge as mb
        busy = "yes" if mb.any_turn_active() else "no"
        name = f"@{BOT_USERNAME}" if BOT_USERNAME else "this bot"
        await _send(session, chat_id,
                    f"Bridge: <b>{name}</b>\nMode: <b>{telegram_mode(str(chat_id))}</b>\n"
                    f"Busy: {busy}")
    else:
        await _send(session, chat_id, "Unknown command. Try /help.")


async def _keep_typing(session: aiohttp.ClientSession, chat_id, stop: asyncio.Event) -> None:
    """Refresh the 'typing…' hint for the length of a turn (it lapses ~5s)."""
    while not stop.is_set():
        try:
            await _api(session, "sendChatAction", chat_id=chat_id, action="typing")
        except TelegramError:
            pass
        try:
            await asyncio.wait_for(stop.wait(), 4.5)
        except asyncio.TimeoutError:
            continue


# Telegram's chat action can only say "typing...", so the live phase is shown in
# one editable message instead. Telegram rate-limits edits, so updates are
# throttled; a fast turn never flashes the bubble because the first send waits.
_STATUS_DELAY = 0.7
_STATUS_INTERVAL = 1.3
_STATUS_EMOJI = {"thinking": "🧠", "routing": "🧭", "reasoning": "🧠",
                 "responding": "💬", "tool": "⚙️", "notice": "🔔",
                 "brain_switch": "🔀"}


class _StatusMessage:
    """One editable Telegram message that names the step a turn is on.

    The phone shows the same labels from ``live_turn.phase_for``; Telegram's
    chat action cannot carry custom text, so this edits a message in place.
    ``emit`` is called from the turn's worker thread and only schedules work on
    the bridge loop; the API calls run there.
    """

    def __init__(self, session: aiohttp.ClientSession, chat_id) -> None:
        self.session = session
        self.chat_id = chat_id
        self.loop = asyncio.get_running_loop()
        self.latest = ""
        self.shown = ""
        self.message_id = None
        self.last = 0.0
        self.dead = False
        self.lock = asyncio.Lock()

    def emit(self, kind: str, payload) -> None:
        if kind != "status" or self.dead:
            return
        info = payload if isinstance(payload, dict) else {}
        if info.get("phase") in ("complete", "error", "stopped"):
            return
        label = str(info.get("label") or "").strip()
        if not label:
            return
        emoji = _STATUS_EMOJI.get(str(info.get("phase") or ""), "⏳")
        self.latest = f"{emoji} {label}…"
        if not self.loop.is_closed():
            try:
                asyncio.run_coroutine_threadsafe(self._update(), self.loop)
            except RuntimeError:  # the bridge loop stopped mid-turn
                pass

    async def _update(self) -> None:
        async with self.lock:
            if self.dead or self.latest == self.shown:
                return
            if self.message_id is None:
                # Let a quick reply land first: a fast turn shows no bubble.
                await asyncio.sleep(_STATUS_DELAY)
                if self.dead or self.latest == self.shown:
                    return
                text = self.latest
                try:
                    sent = await _api(self.session, "sendMessage",
                                      chat_id=self.chat_id, text=text,
                                      disable_notification=True,
                                      disable_web_page_preview=True)
                except TelegramError:
                    return
                self.message_id = (sent or {}).get("message_id")
                self.shown = text
                self.last = time.monotonic()
                return
            wait = _STATUS_INTERVAL - (time.monotonic() - self.last)
            if wait > 0:
                await asyncio.sleep(wait)
            if self.dead or self.latest == self.shown:
                return
            text = self.latest
            try:
                await _api(self.session, "editMessageText",
                           chat_id=self.chat_id, message_id=self.message_id,
                           text=text)
            except TelegramError:
                return
            self.shown = text
            self.last = time.monotonic()

    async def finish(self) -> None:
        """Remove the bubble; the answer follows on its own."""
        self.dead = True
        if self.message_id is None:
            return
        with contextlib.suppress(TelegramError):
            await _api(self.session, "deleteMessage", chat_id=self.chat_id,
                       message_id=self.message_id)


async def _run_turn(session: aiohttp.ClientSession, chat_id, text: str,
                    principal=None) -> None:
    from freeda_app.bridges import mobile_bridge as mb
    if mb.client is None:
        await _send(session, chat_id, "⚠️ The model client failed to start.")
        return
    # Turns run per principal: this message queues behind only the same person's
    # earlier turn, never behind the owner's or another person's.
    stop = asyncio.Event()
    typing = asyncio.create_task(_keep_typing(session, chat_id, stop))
    status = _StatusMessage(session, chat_id)
    error = None
    try:
        chat = str(chat_id)
        result = await mb.run_turn(text, telegram_mode(chat), source="telegram",
                                   write=lambda m: apply_telegram_mode(m, chat),
                                   principal=principal, emit=status.emit)
    except Exception as exc:  # noqa: BLE001 - report, never crash the poller
        error = exc
    finally:
        stop.set()
        typing.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await typing
    await status.finish()
    if error is not None:
        log(f"turn failed: {type(error).__name__}: {error}")
        await _send(session, chat_id, f"⚠️ {type(error).__name__}: {error}")
        return
    await _send_reply(session, chat_id, result.get("reply") or "")


# ---------------------------------------------------------------------------
# Approval cards
# ---------------------------------------------------------------------------
def _callback_token(request_id: str, approved: bool, option: str) -> str:
    """A short, unique token for an inline button (callback_data caps at 64B)."""
    token = f"c{next(_CB_SEQ)}"
    _CALLBACKS[token] = (request_id, approved, option)
    return token


async def _send_card(session: aiohttp.ClientSession, chat_id, payload: dict) -> None:
    lines = ["<b>" + html.escape(str(payload.get("title") or "Freeda needs approval")) + "</b>"]
    if payload.get("message"):
        lines.append(html.escape(str(payload["message"])))
    if payload.get("code"):
        lines.append("<pre>" + html.escape(str(payload["code"])) + "</pre>")
    for row in payload.get("meta") or []:
        lines.append("<b>" + html.escape(str(row.get("label") or "")) + ":</b> "
                     + html.escape(str(row.get("value") or "")))
    lines.append(html.escape(str(payload.get("question") or "Do you want me to proceed?")))
    request_id = str(payload["id"])
    keyboard = [[
        {"text": str(payload.get("approve_label") or "Approve"),
         "callback_data": _callback_token(request_id, True, "")},
        {"text": str(payload.get("deny_label") or "Deny"),
         "callback_data": _callback_token(request_id, False, "")},
    ]]
    for option in payload.get("options") or []:
        label = str(option.get("label") or option.get("id") or "Option")
        keyboard.append([{"text": label,
                          "callback_data": _callback_token(request_id, True,
                                                           str(option.get("id") or ""))}])
    await _send(session, chat_id, "\n".join(lines), keyboard=keyboard)


def _card_chat(principal=None) -> str:
    """The chat a card for ``principal`` goes to: their own, else the last chat."""
    if principal is not None:
        chat = _CHAT_BY_PRINCIPAL.get(_principal_key(principal), "")
        if chat:
            return chat
    return _LAST_CHAT


def show_card(payload: dict, principal=None) -> bool:
    """Present an approval card in Telegram. Called from the bridge's broker.

    Runs on the turn's thread, so the send is scheduled onto the bridge loop.
    ``principal`` names the person the turn belongs to, so a concurrent turn's
    card goes back to their own chat; without it the last chat is used. Returns
    True when a card was queued (the broker then waits for the reply);
    multi-field question forms are declined here and answered from the desktop.
    """
    chat = _card_chat(principal)
    if _LOOP is None or _SESSION is None or not chat:
        return False
    request_id = str((payload or {}).get("id") or "")
    if not request_id:
        return False
    if payload.get("fields"):
        # Phase 2 will render these; for now forward the cancel so the tool
        # never hangs, and tell the user where to answer.
        try:
            from freeda_app.runtime import approvals
            approvals.BROKER.resolve(request_id, False, "answer this from Freeda Desktop")
        except Exception:  # noqa: BLE001 - best effort
            pass
        asyncio.run_coroutine_threadsafe(
            _send(_SESSION, chat,
                  "📝 OpenCode asked a question — answer it from Freeda Desktop "
                  "(Telegram forms arrive in phase 2)."),
            _LOOP)
        return True
    asyncio.run_coroutine_threadsafe(_send_card(_SESSION, chat, payload), _LOOP)
    return True


async def _on_callback(session: aiohttp.ClientSession, query: dict) -> None:
    user_id = str(((query.get("from") or {}).get("id")) or "")
    if user_id not in ALLOWED_USERS:
        return
    if principal_for(user_id) is None:
        log(f"ignoring callback from unmapped user {user_id}")
        return
    with contextlib.suppress(TelegramError):
        await _api(session, "answerCallbackQuery", callback_query_id=query.get("id"))
    entry = _CALLBACKS.pop(str(query.get("data") or "").strip(), None)
    if not entry:
        return
    request_id, approved, option = entry
    from freeda_app.runtime import approvals
    from freeda_app.runtime import approval_relay
    ok = approvals.BROKER.resolve(request_id, approved, option=option)
    if not ok:
        ok = await asyncio.to_thread(approval_relay.answer, request_id, approved,
                                     option, "", "telegram")
    message = query.get("message") or {}
    chat = message.get("chat") or {}
    if chat.get("id") is not None and message.get("message_id") is not None:
        with contextlib.suppress(TelegramError):
            await _api(session, "editMessageReplyMarkup", chat_id=chat["id"],
                       message_id=message["message_id"],
                       reply_markup={"inline_keyboard": []})
    log(f"card {request_id} -> {'approved' if approved else 'denied'}"
        + (f" ({option})" if option else "")
        + ("" if ok else " (no longer pending)"))


# ---------------------------------------------------------------------------
# Update handling and the poll loop
# ---------------------------------------------------------------------------
async def _on_message(session: aiohttp.ClientSession, message: dict) -> None:
    global _LAST_CHAT
    chat_id = (message.get("chat") or {}).get("id")
    user_id = str(((message.get("from") or {}).get("id")) or "")
    text = (message.get("text") or "").strip()
    if user_id not in ALLOWED_USERS:
        log(f"ignoring message from user {user_id} (chat {chat_id})")
        return
    if ALLOWED_CHAT and str(chat_id) != ALLOWED_CHAT:
        log(f"ignoring chat {chat_id} (TELEGRAM_ALLOWED_CHAT_ID is set)")
        return
    principal = principal_for(user_id)
    if principal is None:
        log(f"ignoring message from unmapped user {user_id} (chat {chat_id})")
        return
    _LAST_CHAT = str(chat_id)
    _CHAT_BY_PRINCIPAL[_principal_key(principal)] = str(chat_id)
    if not text:
        await _send(session, chat_id, "I can only read text for now.")
        return
    if text.startswith("/"):
        await _on_command(session, chat_id, text)
        return
    await _run_turn(session, chat_id, text, principal=principal)


async def _dispatch(session: aiohttp.ClientSession, update: dict) -> None:
    try:
        if "message" in update:
            await _on_message(session, update["message"])
        elif "callback_query" in update:
            await _on_callback(session, update["callback_query"])
    except Exception as exc:  # noqa: BLE001 - one bad update must not stop the poller
        log(f"update {update.get('update_id')} failed: {type(exc).__name__}: {exc}")


async def _drain(session: aiohttp.ClientSession) -> int:
    """Offset past the backlog so a restart does not replay old messages."""
    try:
        last = await _api(session, "getUpdates", _timeout=20, offset=-1, timeout=0)
    except TelegramError:
        return 0
    if last:
        return int(last[-1].get("update_id") or 0) + 1
    return 0


async def serve(poll_timeout: int = _POLL_TIMEOUT) -> None:
    """Long-poll Telegram forever, dispatching each update on its own task."""
    global _SESSION, _LOOP
    if not enabled():
        log("disabled: set TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_USER_ID in .env")
        return
    _LOOP = asyncio.get_running_loop()
    async with aiohttp.ClientSession() as session:
        _SESSION = session
        try:
            me = await _api(session, "getMe")
        except TelegramError as exc:
            log(f"getMe failed, not polling: {exc}")
            return
        username = (me or {}).get("username") or BOT_USERNAME or "?"
        log(f"bridge up as @{username} (allowed users: {', '.join(sorted(ALLOWED_USERS))})")
        offset = await _drain(session)
        while True:
            try:
                updates = await _api(session, "getUpdates", _timeout=poll_timeout + 20,
                                     offset=offset, timeout=poll_timeout,
                                     allowed_updates=["message", "callback_query"])
            except TelegramError as exc:
                log(f"getUpdates failed, retrying in 5s: {exc}")
                await asyncio.sleep(5)
                continue
            for update in updates or []:
                offset = max(offset, int(update.get("update_id") or 0) + 1)
                asyncio.create_task(_dispatch(session, update))
