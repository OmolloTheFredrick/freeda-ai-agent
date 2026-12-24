"""Freeda Workspace - a full desktop UI bridging the HTML design to Python.

Run this directly for a standalone window:
    python workspace.py

Integrate with Freeda:
    import workspace

    api = workspace.WorkspaceApi()
    win = webview.create_window("Freeda Workspace", html=workspace.PAGE,
                                js_api=api)
    workspace.attach(win, api)   # shares assistant.TTS + one busy lock
"""
from __future__ import annotations

import base64
import difflib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

from freeda_app.paths import assets_dir, repo_root
from freeda_app.integrations import gmail_inbox
from freeda_app.integrations import outlook_inbox
from freeda_app.integrations import m365_calendar
from freeda_app.integrations import m365_session
from freeda_app.integrations import google_calendar
from freeda_app.shared import macos_app
from freeda_app.runtime import inplace_restart
import webview




if __name__ == "__main__":
    from freeda_app.surfaces.workspace_pages import load_env
    load_env()

# Dock identity (macOS): re-exec into a real "Freeda Workspace.app" so the tile
# is named and iconed instead of showing the generic Python rocket.
IDENTITY = macos_app.Identity(
    name="Freeda Workspace",
    bundle_id="ai.freeda.workspace",
    icons=("workspace-icon.png", "freeda-avatar.png"),
    script=__file__,
)

# ---------------------------------------------------------------------------
# The UI (Your HTML)
# ---------------------------------------------------------------------------
# (This is the exact HTML you provided, just wrapped in a Python string)
PAGE = (assets_dir() / "workspace.html").read_text(encoding="utf-8")








_HOME_PAGE: Optional[str] = None
#: Which Home page the workspace serves. The improved Home is the default;
#: FREEDA_HOME_PAGE=workspace_home.html restores the original without a code edit.
_HOME_PAGE_FILE = os.environ.get("FREEDA_HOME_PAGE") or "workspace_home_claude.html"




_LEVEL_STYLE = {
    "info": ("bg-[#38bdf8]", "bg-sky-500/15 border border-sky-400/30 text-sky-300"),
    "success": ("bg-emerald-400", "bg-emerald-500/15 border border-emerald-400/30 text-emerald-400"),
    "warning": ("bg-amber-400", "bg-amber-500/15 border border-amber-400/30 text-amber-300"),
    "critical": ("bg-rose-400", "bg-rose-500/15 border border-rose-400/30 text-rose-300"),
}








# ---------------------------------------------------------------------------
# Home inbox (``FREEDA_HOME_INBOX``)
#
# ``home_html()`` renders from this cache so the UI thread never calls Gmail;
# ``WorkspaceApi.inbox_refresh()`` (the card's Refresh, on a bridge thread) is
# the only writer. The flag is off by default, so the card keeps its demo body.
# ---------------------------------------------------------------------------
_INBOX_LOCK = threading.Lock()
_INBOX_CACHE: dict[str, Any] = {"at": 0.0, "rows": [], "error": "", "status": "cold"}
_INBOX_TTL = 120.0
# The expandable list (§13): the newest messages across sources, unread first
# then read. `_INBOX_PREVIEW` show in the mini card; the rest sit behind
# "Show more" up to `_INBOX_EXPANDED`. `_INBOX_FETCH` is the newest fetched per
# source, and `_INBOX_QUERY` reads the inbox (read + unread) so the expanded view
# can include the newest read mail.
_INBOX_PREVIEW = 5
_INBOX_EXPANDED = 15
_INBOX_FETCH = 15
_INBOX_QUERY = "in:inbox"

# The Outlook leg of the same card (scope §12): its own cache + TTL, merged in
# only when both FREEDA_HOME_INBOX and FREEDA_OFFICE_365 are on.
_OUTLOOK_INBOX_LOCK = threading.Lock()
_OUTLOOK_INBOX_CACHE: dict[str, Any] = {"at": 0.0, "rows": [], "error": "", "status": "cold"}
_OUTLOOK_INBOX_TTL = 120.0


















_OUTLOOK_CAL_LOCK = threading.Lock()
_OUTLOOK_CAL_CACHE: dict[str, Any] = {"at": 0.0, "rows": [], "error": "", "status": "cold"}
_OUTLOOK_CAL_TTL = 120.0










_GOOGLE_CAL_LOCK = threading.Lock()
_GOOGLE_CAL_CACHE: dict[str, Any] = {"at": 0.0, "rows": [], "error": "", "status": "cold"}
_GOOGLE_CAL_TTL = 120.0


















_CAREER_STATE_STYLE = {
    "applied":     ("bg-emerald-500/15 border border-emerald-400/30 text-emerald-300", "applied"),
    "tailored":    ("bg-emerald-500/15 border border-emerald-400/30 text-emerald-300", "tailored"),
    "shortlisted": ("bg-sky-500/15 border border-sky-400/30 text-sky-300", "shortlisted"),
    "briefed":     ("bg-indigo-500/15 border border-indigo-400/30 text-indigo-300", "briefed"),
    "failed":      ("bg-red-500/15 border border-red-400/30 text-red-300", "failed"),
    "new":         ("bg-amber-500/15 border border-amber-400/30 text-amber-300", "new"),
}












from freeda_app.surfaces.workspace_pages import (
    _embed_asset, _embed_avatar, _embed_face, _embed_ide, _enable_turn_recovery_page,
    _inject_tools,
)

PAGE = _embed_ide(_inject_tools(_embed_avatar(_embed_face(PAGE))))




PAGE = _enable_turn_recovery_page(PAGE)


# ---------------------------------------------------------------------------
# Python Bridge (JS -> Python)
# ---------------------------------------------------------------------------


_OC_ERROR_TITLES = (
    ("provider.quota", "Usage limit reached"),
    ("provider.free-limit", "Usage limit reached"),
    ("provider.rate", "Rate limited by provider"),
    ("provider.auth", "Provider rejected the credentials"),
    ("provider.transport", "Network error talking to the provider"),
    ("provider.content-filter", "Response blocked by the provider"),
    ("provider.context", "Context window exceeded"),
    ("provider", "Provider error"),
    ("tool", "Tool error"),
)
















CONV_PREFIX = "conv:"

# An in-place restart waits for the running turn before it re-execs, polling every
# ``_RESTART_POLL`` seconds; ``RESTART_MAX_WAIT`` caps the wait so a genuinely
# stuck turn cannot hold the restart forever (0 disables the cap). See
# ``WorkspaceApi.finish_live_turns_for_restart``.
_RESTART_POLL = 0.5
RESTART_MAX_WAIT = float(os.environ.get("FREEDA_WORKSPACE_RESTART_MAX_WAIT") or 1800)
# If the wait cap elapses with the turn still running, the restart asks this
# window's own turn to stop and gives its backend this long to tear down the
# process tree before the turn is closed (incident 009, docs/INCIDENTS.md).
_RESTART_CLEANUP_WAIT = float(
    os.environ.get("FREEDA_WORKSPACE_RESTART_CLEANUP_WAIT") or 10)


def weave_code_conversations(data: dict[str, Any], folder: str) -> None:
    """Expose one stable ``conv:`` row per Freeda conversation in this folder.

    OpenCode native session rows linked to a Freeda conversation are hidden;
    unlinked native sessions remain available as standalone legacy rows.

    Phase 3 (spec §10.2): one project session per code folder, so only the
    newest conversation in this folder is listed. Its older siblings are still
    hidden from the native list (they are Freeda sessions, not standalone).
    """
    from freeda_app.runtime import code_backend

    conversations = code_backend.conversations_in(folder)
    # The folder's active conversation wins over "newest": after a pointer
    # switch the sidebar's one project row must be the conversation in use.
    target = code_backend._real(os.path.expanduser(folder or ""))
    active = (str(code_backend.conversation() or "")
              if target and target == code_backend._real(code_backend.folder()) else "")
    conversations.sort(key=lambda row: row["conversation"] != active)
    visible_conversations = {row["conversation"] for row in conversations}
    rows = [row for row in (data.get("sessions") or [])
            if code_backend.conversation_for("opencode", str(row.get("id") or ""))
            not in visible_conversations]
    extra = []
    for conv in conversations[:1]:
        turns = code_backend.read_turns(conv["conversation"])
        first = next((t["content"] for t in turns if t.get("role") == "user"), "")
        # A stored title (``code_backend.set_title``) is the owner's name for the
        # session; only fall back to the first prompt when none was set.
        title = (str(conv.get("title") or "").strip()
                 or " ".join(str(first).split())[:80] or "Code conversation")
        names = [_facade()._OpenCodeProjectService._BACKEND_NAMES.get(b, b) for b in conv["backends"]]
        labels = " · ".join(names or ["Freeda"])
        extra.append({
            "id": CONV_PREFIX + conv["conversation"],
            "directory": folder, "title": title,
            "subtitle": labels + f" · {sum(1 for t in turns if t.get('role') == 'assistant')} turns",
            "outcome": "", "kind": "conversation", "backends": conv["backends"],
            "updated": conv["updated"] * 1000.0,
            "age": _facade()._OpenCodeProjectService._age(conv["updated"] * 1000.0),
        })
    if extra:
        rows = sorted(rows + extra, key=lambda r: float(r.get("updated") or 0), reverse=True)
    data["sessions"] = rows


def _leaf_events():
    import importlib
    return importlib.import_module("freeda_app.surfaces.wsapi_events")


def _leaf_home():
    import importlib
    return importlib.import_module("freeda_app.surfaces.wsapi_home")


def _leaf_career():
    import importlib
    return importlib.import_module("freeda_app.surfaces.wsapi_career")


def _leaf_live():
    import importlib
    return importlib.import_module("freeda_app.surfaces.wsapi_live")


def _leaf_sessions():
    import importlib
    return importlib.import_module("freeda_app.surfaces.wsapi_sessions")


def _leaf_state():
    import importlib
    return importlib.import_module("freeda_app.surfaces.wsapi_state")


def _leaf_transcript():
    import importlib
    return importlib.import_module("freeda_app.surfaces.wsapi_transcript")


class WorkspaceApi:
    """pywebview bridge: JS -> Python for turns, modes, sessions and voice.

    Python -> JS goes through ``window.FreedaBridge.onEvent(...)``. The model
    client's own stream (route/reasoning/tool_start/tool_end/text/error) is
    forwarded by registering this object as an event sink on ``assistant``.
    """

    # The UI has one mode; Freeda has three independent toggles.
    _TOGGLES = {
        "chat": (0, 0, 0),
        "plan": (1, 0, 0),   # "Brain" in the UI
        "work": (0, 1, 0),
        "code": (0, 0, 1),
    }

    def __init__(self, *args, **kwargs): _leaf_home().__init__(self, *args, **kwargs)

    # -- wiring ------------------------------------------------------------
    def attach(self, *args, **kwargs): return _leaf_home().attach(self, *args, **kwargs)
    def home_html(self, *args, **kwargs): return _leaf_home().home_html(self, *args, **kwargs)
    def ihsan_demo_dashboard(self, *args, **kwargs): return _leaf_home().ihsan_demo_dashboard(self, *args, **kwargs)
    def notifications_delete(self, *args, **kwargs): return _leaf_home().notifications_delete(self, *args, **kwargs)
    def notifications_mark_read(self, *args, **kwargs): return _leaf_home().notifications_mark_read(self, *args, **kwargs)
    def notifications_mark_all_read(self, *args, **kwargs): return _leaf_home().notifications_mark_all_read(self, *args, **kwargs)
    def outlook_calendar_refresh(self, *args, **kwargs): return _leaf_home().outlook_calendar_refresh(self, *args, **kwargs)
    def google_calendar_refresh(self, *args, **kwargs): return _leaf_home().google_calendar_refresh(self, *args, **kwargs)
    def inbox_refresh(self, *args, **kwargs): return _leaf_home().inbox_refresh(self, *args, **kwargs)
    @staticmethod
    def _notification_action(*args, **kwargs): return _leaf_home()._notification_action(*args, **kwargs)
    # -- career (Home career widgets) -------------------------------------
    def career_shortlist(self, *args, **kwargs): return _leaf_career().career_shortlist(self, *args, **kwargs)
    def career_dismiss(self, *args, **kwargs): return _leaf_career().career_dismiss(self, *args, **kwargs)
    def career_add_link(self, *args, **kwargs): return _leaf_career().career_add_link(self, *args, **kwargs)
    def career_role_detail(self, *args, **kwargs): return _leaf_career().career_role_detail(self, *args, **kwargs)
    def career_save_drafts(self, *args, **kwargs): return _leaf_career().career_save_drafts(self, *args, **kwargs)
    def career_generate_insights(self, *args, **kwargs): return _leaf_career().career_generate_insights(self, *args, **kwargs)
    def career_preview_form(self, *args, **kwargs): return _leaf_career().career_preview_form(self, *args, **kwargs)
    #: Live apply runs started from the UI, keyed by job id.
    _APPLY_THREADS: dict[str, Any] = {}

    def career_apply_start(self, *args, **kwargs): return _leaf_career().career_apply_start(self, *args, **kwargs)
    @staticmethod
    def _career_action(*args, **kwargs): return _leaf_career()._career_action(*args, **kwargs)
    def reminders_add(self, *args, **kwargs): return _leaf_home().reminders_add(self, *args, **kwargs)
    def reminders_done(self, *args, **kwargs): return _leaf_home().reminders_done(self, *args, **kwargs)
    def reminders_undo(self, *args, **kwargs): return _leaf_home().reminders_undo(self, *args, **kwargs)
    def reminders_snooze(self, *args, **kwargs): return _leaf_home().reminders_snooze(self, *args, **kwargs)
    def reminders_delete(self, *args, **kwargs): return _leaf_home().reminders_delete(self, *args, **kwargs)
    # -- task planner (Home tasks widget) ---------------------------------
    def tasks_add(self, *args, **kwargs): return _leaf_home().tasks_add(self, *args, **kwargs)
    def tasks_done(self, *args, **kwargs): return _leaf_home().tasks_done(self, *args, **kwargs)
    def tasks_undo(self, *args, **kwargs): return _leaf_home().tasks_undo(self, *args, **kwargs)
    def tasks_assign(self, *args, **kwargs): return _leaf_home().tasks_assign(self, *args, **kwargs)
    def tasks_delete(self, *args, **kwargs): return _leaf_home().tasks_delete(self, *args, **kwargs)
    def tasks_goal_add(self, *args, **kwargs): return _leaf_home().tasks_goal_add(self, *args, **kwargs)
    def tasks_goal_delete(self, *args, **kwargs): return _leaf_home().tasks_goal_delete(self, *args, **kwargs)
    # -- calendar (Home Calendar & Meetings widget) -----------------------
    def calendar_add(self, *args, **kwargs): return _leaf_home().calendar_add(self, *args, **kwargs)
    def calendar_delete(self, *args, **kwargs): return _leaf_home().calendar_delete(self, *args, **kwargs)
    @classmethod
    def _calendar_action(cls, *args, **kwargs): return _leaf_home()._calendar_action(cls, *args, **kwargs)
    @classmethod
    def _resolve_due_optional(cls, *args, **kwargs): return _leaf_home()._resolve_due_optional(cls, *args, **kwargs)
    @classmethod
    def _task_action(cls, *args, **kwargs): return _leaf_home()._task_action(cls, *args, **kwargs)
    @staticmethod
    def _resolve_due_text(*args, **kwargs): return _leaf_home()._resolve_due_text(*args, **kwargs)
    @classmethod
    def _reminder_action(cls, *args, **kwargs): return _leaf_state()._reminder_action(cls, *args, **kwargs)
    def detach(self, *args, **kwargs): return _leaf_state().detach(self, *args, **kwargs)
    def set_presenter(self, *args, **kwargs): return _leaf_state().set_presenter(self, *args, **kwargs)
    def sync_state(self, *args, **kwargs): return _leaf_state().sync_state(self, *args, **kwargs)
    def get_tools(self, *args, **kwargs): return _leaf_state().get_tools(self, *args, **kwargs)
    _CODE_TOOL_NOTES = {
        "opencode": "OpenCode runs this turn with its own tools via `opencode run`.",
        "copilot": "GitHub Copilot runs this turn with its own tools via the Copilot SDK.",
        "codex": "OpenAI Codex runs this turn with its own tools via `codex app-server`.",
    }

    def _code_tools_note(self, *args, **kwargs): return _leaf_state()._code_tools_note(self, *args, **kwargs)
    def model_info(self, *args, **kwargs): return _leaf_state().model_info(self, *args, **kwargs)
    def terminal_info(self, *args, **kwargs): return _leaf_state().terminal_info(self, *args, **kwargs)
    def set_terminal_brain(self, *args, **kwargs): return _leaf_state().set_terminal_brain(self, *args, **kwargs)
    def reset_terminal_brain(self, *args, **kwargs): return _leaf_state().reset_terminal_brain(self, *args, **kwargs)
    # -- sessions ----------------------------------------------------------
    def list_projects(self, *args, **kwargs): return _leaf_state().list_projects(self, *args, **kwargs)
    def list_project_sessions(self, *args, **kwargs): return _leaf_state().list_project_sessions(self, *args, **kwargs)
    _CONV_PREFIX = CONV_PREFIX

    def _weave_session_list(self, *args, **kwargs): return _leaf_state()._weave_session_list(self, *args, **kwargs)
    def delete_project_session(self, *args, **kwargs): return _leaf_state().delete_project_session(self, *args, **kwargs)
    def set_backend_session(self, *args, **kwargs): return _leaf_state().set_backend_session(self, *args, **kwargs)
    # -- Usage metrics -------------------------------------------------------
    def usage_summary(self, *args, **kwargs): return _leaf_state().usage_summary(self, *args, **kwargs)
    def open_project_session(self, *args, **kwargs): return _leaf_state().open_project_session(self, *args, **kwargs)
    def _continue_code(self, *args, **kwargs): return _leaf_state()._continue_code(self, *args, **kwargs)
    @staticmethod
    def _history_text_key(*args, **kwargs): return _leaf_state()._history_text_key(*args, **kwargs)
    def _opencode_history_rows(self, *args, **kwargs): return _leaf_state()._opencode_history_rows(self, *args, **kwargs)
    def _native_history_rows(self, *args, **kwargs): return _leaf_state()._native_history_rows(self, *args, **kwargs)
    def _hydrate_conversation_page(self, *args, **kwargs): return _leaf_state()._hydrate_conversation_page(self, *args, **kwargs)
    @staticmethod
    def _block_key(*args, **kwargs): return _leaf_state()._block_key(*args, **kwargs)
    @classmethod
    def _merge_native_blocks(cls, *args, **kwargs): return _leaf_transcript()._merge_native_blocks(cls, *args, **kwargs)
    def _conversation_page(self, *args, **kwargs): return _leaf_transcript()._conversation_page(self, *args, **kwargs)
    @staticmethod
    def _recover_lost_turn(*args, **kwargs): return _leaf_transcript()._recover_lost_turn(*args, **kwargs)
    def _open_conversation(self, *args, **kwargs): return _leaf_transcript()._open_conversation(self, *args, **kwargs)
    def load_transcript_page(self, *args, **kwargs): return _leaf_transcript().load_transcript_page(self, *args, **kwargs)
    # -- attachments -------------------------------------------------------
    def pick_attachments(self, *args, **kwargs): return _leaf_transcript().pick_attachments(self, *args, **kwargs)
    # -- in-app file dialog ------------------------------------------------
    def browse_locations(self, *args, **kwargs): return _leaf_transcript().browse_locations(self, *args, **kwargs)
    def browse_dir(self, *args, **kwargs): return _leaf_transcript().browse_dir(self, *args, **kwargs)
    def file_thumbnail(self, *args, **kwargs): return _leaf_transcript().file_thumbnail(self, *args, **kwargs)
    def file_text_preview(self, *args, **kwargs): return _leaf_transcript().file_text_preview(self, *args, **kwargs)
    def choose_files(self, *args, **kwargs): return _leaf_transcript().choose_files(self, *args, **kwargs)
    def reveal_path(self, *args, **kwargs): return _leaf_transcript().reveal_path(self, *args, **kwargs)
    def stage_attachment(self, *args, **kwargs): return _leaf_transcript().stage_attachment(self, *args, **kwargs)
    def attachment_preview(self, *args, **kwargs): return _leaf_transcript().attachment_preview(self, *args, **kwargs)
    def project_attachment(self, *args, **kwargs): return _leaf_transcript().project_attachment(self, *args, **kwargs)
    def open_attachment(self, *args, **kwargs): return _leaf_transcript().open_attachment(self, *args, **kwargs)
    # -- live transcript (SSE) --------------------------------------------
    def watch_project_session(self, *args, **kwargs): return _leaf_transcript().watch_project_session(self, *args, **kwargs)
    def unwatch_project_session(self, *args, **kwargs): return _leaf_transcript().unwatch_project_session(self, *args, **kwargs)
    def watch_code_compactions(self, *args, **kwargs): return _leaf_transcript().watch_code_compactions(self, *args, **kwargs)
    def stop_compaction_watch(self, *args, **kwargs): return _leaf_transcript().stop_compaction_watch(self, *args, **kwargs)
    def _live_reader(self, *args, **kwargs): return _leaf_transcript()._live_reader(self, *args, **kwargs)
    @staticmethod
    def _part_key(*args, **kwargs): return _leaf_transcript()._part_key(*args, **kwargs)
    @staticmethod
    def _error_text(*args, **kwargs): return _leaf_transcript()._error_text(*args, **kwargs)
    @classmethod
    def _tool_output(cls, *args, **kwargs): return _leaf_transcript()._tool_output(cls, *args, **kwargs)
    def _status_label(self, *args, **kwargs): return _leaf_transcript()._status_label(self, *args, **kwargs)
    def _live_event(self, *args, **kwargs): return _leaf_live()._live_event(self, *args, **kwargs)
    def _live_gauge(self, *args, **kwargs): return _leaf_live()._live_gauge(self, *args, **kwargs)
    def _live_error(self, *args, **kwargs): return _leaf_live()._live_error(self, *args, **kwargs)
    # -- live journal publishing (Phase 2) --------------------------------
    # A native OpenCode session this window is merely *watching* (not one of
    # Freeda's own turns, which assistant.ask already journals) is mirrored into
    # the same session journal, so the phone can follow it too. Every step is
    # best-effort: a journal failure must never disturb the live view.
    def _live_session_for(self, *args, **kwargs): return _leaf_live()._live_session_for(self, *args, **kwargs)
    def _live_prompt_for_session(self, *args, **kwargs): return _leaf_live()._live_prompt_for_session(self, *args, **kwargs)
    def _live_turn_start(self, *args, **kwargs): return _leaf_live()._live_turn_start(self, *args, **kwargs)
    def _live_turn_push(self, *args, **kwargs): return _leaf_live()._live_turn_push(self, *args, **kwargs)
    def _live_turn_finish(self, *args, **kwargs): return _leaf_live()._live_turn_finish(self, *args, **kwargs)
    def _live_turn_busy(self, *args, **kwargs): return _leaf_live()._live_turn_busy(self, *args, **kwargs)
    @staticmethod
    def _assistant_busy(*args, **kwargs): return _leaf_live()._assistant_busy(*args, **kwargs)
    def _restart_busy(self, *args, **kwargs): return _leaf_live()._restart_busy(self, *args, **kwargs)
    def finish_live_turns_for_restart(self, *args, **kwargs): return _leaf_live().finish_live_turns_for_restart(self, *args, **kwargs)
    def _live_abort_local(self, *args, **kwargs): return _leaf_live()._live_abort_local(self, *args, **kwargs)
    def _live_publish(self, *args, **kwargs): return _leaf_live()._live_publish(self, *args, **kwargs)
    def _queue_delta(self, *args, **kwargs): return _leaf_live()._queue_delta(self, *args, **kwargs)
    def _close_part(self, *args, **kwargs): return _leaf_live()._close_part(self, *args, **kwargs)
    def _live_flusher(self, *args, **kwargs): return _leaf_live()._live_flusher(self, *args, **kwargs)
    def _live_call(self, *args, **kwargs): return _leaf_live()._live_call(self, *args, **kwargs)
    def _client(self, *args, **kwargs): return _leaf_live()._client(self, *args, **kwargs)
    def list_sessions(self, *args, **kwargs): return _leaf_live().list_sessions(self, *args, **kwargs)
    def delete_session(self, *args, **kwargs): return _leaf_live().delete_session(self, *args, **kwargs)
    @staticmethod
    def _restore_failed_chat_activity(*args, **kwargs): return _leaf_live()._restore_failed_chat_activity(*args, **kwargs)
    def open_session(self, *args, **kwargs): return _leaf_sessions().open_session(self, *args, **kwargs)
    def rename_session(self, *args, **kwargs): return _leaf_sessions().rename_session(self, *args, **kwargs)
    # -- IDE overlay -------------------------------------------------------
    # The IDE page (ide.PAGE) runs in an iframe above the workspace and calls
    # ide_call(); its terminal output and chat stream come back as "ide" events.
    _IDE_METHODS = frozenset({
        "info", "list_files", "read", "write", "run", "new_file", "set_root", "ui_get", "ui_set",
        "chat", "chat_stop", "chat_new", "chat_backends",
        "term_create", "term_write", "term_resize", "term_kill",
        # git panel (gitkit.GitApiMixin): read-only views, stage/commit/switch/fetch, AI helpers
        "git_status", "git_log", "git_branches", "git_worktrees", "git_show", "git_diff",
        "git_stage", "git_unstage", "git_commit", "git_switch", "git_fetch", "git_ai",
    })

    def _ide_api(self, *args, **kwargs): return _leaf_sessions()._ide_api(self, *args, **kwargs)
    def _close_ide(self, *args, **kwargs): return _leaf_sessions()._close_ide(self, *args, **kwargs)
    def ide_open(self, *args, **kwargs): return _leaf_sessions().ide_open(self, *args, **kwargs)
    def ide_call(self, *args, **kwargs): return _leaf_sessions().ide_call(self, *args, **kwargs)
    def _live_view_session(self, *args, **kwargs): return _leaf_sessions()._live_view_session(self, *args, **kwargs)
    def live_turn_snapshot(self, *args, **kwargs): return _leaf_sessions().live_turn_snapshot(self, *args, **kwargs)
    def turn_recovery_html(self, *args, **kwargs): return _leaf_sessions().turn_recovery_html(self, *args, **kwargs)
    def _turn_running(self, *args, **kwargs): return _leaf_sessions()._turn_running(self, *args, **kwargs)
    @staticmethod
    def _continue_prompt(*args, **kwargs): return _leaf_sessions()._continue_prompt(*args, **kwargs)
    def turn_recovery_action(self, *args, **kwargs): return _leaf_sessions().turn_recovery_action(self, *args, **kwargs)
    def live_turn_since(self, *args, **kwargs): return _leaf_sessions().live_turn_since(self, *args, **kwargs)
    def live_turn_claim(self, *args, **kwargs): return _leaf_sessions().live_turn_claim(self, *args, **kwargs)
    # -- Python -> JS ------------------------------------------------------
    def _js(self, *args, **kwargs): return _leaf_sessions()._js(self, *args, **kwargs)
    def _emit(self, *args, **kwargs): return _leaf_sessions()._emit(self, *args, **kwargs)
    # -- approvals ---------------------------------------------------------
    def _on_approval_request(self, *args, **kwargs): return _leaf_sessions()._on_approval_request(self, *args, **kwargs)
    def _relay_approval(self, *args, **kwargs): return _leaf_sessions()._relay_approval(self, *args, **kwargs)
    def _watch_relayed_approvals(self, *args, **kwargs): return _leaf_sessions()._watch_relayed_approvals(self, *args, **kwargs)
    def _on_approval_closed(self, *args, **kwargs): return _leaf_sessions()._on_approval_closed(self, *args, **kwargs)
    def resolve_approval(self, *args, **kwargs): return _leaf_sessions().resolve_approval(self, *args, **kwargs)
    def _log(self, *args, **kwargs): return _leaf_sessions()._log(self, *args, **kwargs)
    def _begin_chat_journal(self, *args, **kwargs): return _leaf_sessions()._begin_chat_journal(self, *args, **kwargs)
    def _finish_chat_journal(self, *args, **kwargs): return _leaf_sessions()._finish_chat_journal(self, *args, **kwargs)
    # -- client event sink -------------------------------------------------
    def _on_client_event(self, *args, **kwargs): return _leaf_events()._on_client_event(self, *args, **kwargs)
    # -- code backend ------------------------------------------------------
    def get_code_backend(self, *args, **kwargs): return _leaf_events().get_code_backend(self, *args, **kwargs)
    def set_code_backend(self, *args, **kwargs): return _leaf_events().set_code_backend(self, *args, **kwargs)
    def set_code_folder(self, *args, **kwargs): return _leaf_events().set_code_folder(self, *args, **kwargs)
    def set_copilot_model(self, *args, **kwargs): return _leaf_events().set_copilot_model(self, *args, **kwargs)
    def set_codex_model(self, *args, **kwargs): return _leaf_events().set_codex_model(self, *args, **kwargs)
    def codex_models(self, *args, **kwargs): return _leaf_events().codex_models(self, *args, **kwargs)
    def copilot_models(self, *args, **kwargs): return _leaf_events().copilot_models(self, *args, **kwargs)
    # -- modes -------------------------------------------------------------
    @property
    def _MODE_LABELS(self): return _leaf_events()._MODE_LABELS(self)
    def modes_info(self, *args, **kwargs): return _leaf_events().modes_info(self, *args, **kwargs)
    def _set_mode(self, *args, **kwargs): return _leaf_events()._set_mode(self, *args, **kwargs)
    def _current_mode(self, *args, **kwargs): return _leaf_events()._current_mode(self, *args, **kwargs)
    def _conversation_title(self, *args, **kwargs): return _leaf_events()._conversation_title(self, *args, **kwargs)
    def _chat_session_resumed(self, *args, **kwargs): return _leaf_events()._chat_session_resumed(self, *args, **kwargs)
    def _open_session(self, *args, **kwargs): return _leaf_events()._open_session(self, *args, **kwargs)
    def _confirm_mode_change(self, *args, **kwargs): return _leaf_events()._confirm_mode_change(self, *args, **kwargs)
    # -- JS -> Python ------------------------------------------------------
    def ask(self, *args, **kwargs): return _leaf_events().ask(self, *args, **kwargs)
    def _run(self, *args, **kwargs): return _leaf_events()._run(self, *args, **kwargs)
    def set_mode(self, *args, **kwargs): return _leaf_events().set_mode(self, *args, **kwargs)
    def new_session(self, *args, **kwargs): return _leaf_events().new_session(self, *args, **kwargs)
    def stop(self, *args, **kwargs): return _leaf_events().stop(self, *args, **kwargs)
    def toggle_voice(self, *args, **kwargs): return _leaf_events().toggle_voice(self, *args, **kwargs)
def _usage_context(source: str, session: str) -> Optional[dict[str, Any]]:
    """Measured gauge + totals for a session, or None when nothing is recorded."""
    if not session:
        return None
    try:
        from freeda_app.runtime import usage_metrics

        return usage_metrics.session_context(source, session)
    except Exception as exc:
        print(f"[workspace] usage context: {exc}", flush=True)
        return None


def _start_copilot() -> None:
    """Start Copilot's runtime early when it is the selected code backend."""
    try:
        import atexit

        from freeda_app.runtime import code_backend
        from freeda_app.runtime import codex_agent
        from freeda_app.runtime import copilot_agent

        atexit.register(copilot_agent.shutdown)
        atexit.register(codex_agent.shutdown)
        if code_backend.backend() == "copilot" and copilot_agent.available():
            copilot_agent.agent().start()
        elif code_backend.backend() == "codex" and codex_agent.available():
            codex_agent.agent().start()
    except Exception as exc:
        print(f"[workspace] copilot start: {exc}", flush=True)


def _stop_copilot() -> None:
    try:
        from freeda_app.runtime import codex_agent
        from freeda_app.runtime import copilot_agent

        threading.Thread(target=copilot_agent.shutdown, daemon=True).start()
        threading.Thread(target=codex_agent.shutdown, daemon=True).start()
    except Exception:
        pass


def _warm_usage() -> None:
    try:
        from freeda_app.runtime import usage_metrics

        usage_metrics.turns()
    except Exception:
        pass


def attach(win: webview.Window, api: Optional[WorkspaceApi] = None) -> WorkspaceApi:
    """Register the bridge against a window created by ``freeda.py``."""
    api = api or WorkspaceApi()
    api.attach(win)
    return api


# ---------------------------------------------------------------------------
# Standalone Launcher
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    # Dock identity first: adopt() may re-exec into "Freeda Workspace.app", and
    # the rename must land before anything touches AppKit.
    IDENTITY.adopt(sys.argv[1:])
    IDENTITY.prepare()

    print("Starting Freeda Workspace...", flush=True)

    from freeda_app.runtime import assistant
    from freeda_app.runtime.local_qwen_client import LocalLMClient

    try:
        _client = LocalLMClient()
    except Exception as exc:  # noqa: BLE001 - report, then let the bridge surface it
        print(f"[workspace] model client failed to start: {exc}", flush=True)
        _client = None

    # The orb window is optional here; assistant tolerates orb_window() -> None.
    assistant.configure(client=_client, orb_window=lambda: None)

    api = WorkspaceApi()
    geo = {"width": 1280, "height": 850}
    geo.update(inplace_restart.saved_geometry("workspace"))
    window = webview.create_window(
        "Freeda Workspace",
        html=PAGE,
        js_api=api,
        min_size=(900, 600),
        frameless=True,
        easy_drag=False,
        on_top=False,
        transparent=True,
        **geo,
    )
    api.attach(window)
    window.events.loaded += api.sync_state
    # An in-place restart (SIGHUP from `freeda restart workspace`) re-execs this
    # script and reopens the window where it was (see ``inplace_restart``).
    inplace_restart.track(lambda: (window.x, window.y, window.width, window.height))
    inplace_restart.install("workspace",
                            before_restart=api.finish_live_turns_for_restart)
    webview.start(IDENTITY.on_gui_ready, debug=False)

# Re-exported lazily (PEP 562): leaf modules reach constants and state back
# here — top-level imports would circularly break a direct leaf import.
_LEAF_NAMES = {'_approvals_counts': 'freeda_app.surfaces.workspace_homefeed_cal', '_brief_bullets_html': 'freeda_app.surfaces.workspace_homefeed_cal', '_brief_card_html': 'freeda_app.surfaces.workspace_homefeed_cal', '_brief_lines_map': 'freeda_app.surfaces.workspace_homefeed_cal', '_brief_row_text': 'freeda_app.surfaces.workspace_homefeed_cal', '_brief_saved': 'freeda_app.surfaces.workspace_homefeed_cal', '_calendar_event_over': 'freeda_app.surfaces.workspace_homefeed_cal', '_calendar_html': 'freeda_app.surfaces.workspace_homefeed_cal', '_career_html': 'freeda_app.surfaces.workspace_homefeed', '_career_score_style': 'freeda_app.surfaces.workspace_homefeed', '_gmail_inbox_html': 'freeda_app.surfaces.workspace_homefeed', '_google_calendar_fetch': 'freeda_app.surfaces.workspace_homefeed_cal', '_google_calendar_row': 'freeda_app.surfaces.workspace_homefeed_cal', '_google_calendar_state': 'freeda_app.surfaces.workspace_homefeed_cal', '_human_due': 'freeda_app.surfaces.workspace_homefeed_cal', '_inbox_cache_fetch': 'freeda_app.surfaces.workspace_homefeed', '_inbox_more_html': 'freeda_app.surfaces.workspace_homefeed', '_inbox_note_html': 'freeda_app.surfaces.workspace_homefeed', '_inbox_rows_html': 'freeda_app.surfaces.workspace_homefeed', '_inbox_source_order': 'freeda_app.surfaces.workspace_homefeed', '_merge_inbox_sources': 'freeda_app.surfaces.workspace_homefeed', '_notif_row_html': 'freeda_app.surfaces.workspace_homefeed', '_notifications_bell_html': 'freeda_app.surfaces.workspace_homefeed', '_outlook_calendar_fetch': 'freeda_app.surfaces.workspace_homefeed_cal', '_outlook_calendar_row': 'freeda_app.surfaces.workspace_homefeed_cal', '_outlook_calendar_state': 'freeda_app.surfaces.workspace_homefeed_cal', '_outlook_inbox_fetch': 'freeda_app.surfaces.workspace_homefeed', '_relative_age': 'freeda_app.surfaces.workspace_homefeed', '_reminders_html': 'freeda_app.surfaces.workspace_homefeed_cal', '_tasks_html': 'freeda_app.surfaces.workspace_homefeed_cal',
    '_ihsan_approvals': 'freeda_app.surfaces.workspace_ihsan', '_ihsan_approvals_body': 'freeda_app.surfaces.workspace_ihsan', '_ihsan_demo_body': 'freeda_app.surfaces.workspace_ihsan', '_ihsan_demo_on': 'freeda_app.surfaces.workspace_ihsan', '_ihsan_fund_body': 'freeda_app.surfaces.workspace_ihsan', '_ihsan_inbox': 'freeda_app.surfaces.workspace_ihsan', '_ihsan_inbox_body': 'freeda_app.surfaces.workspace_ihsan', '_ihsan_refresh_html': 'freeda_app.surfaces.workspace_ihsan', '_ihsan_region': 'freeda_app.surfaces.workspace_ihsan', '_ihsan_scans': 'freeda_app.surfaces.workspace_ihsan', '_ihsan_scans_body': 'freeda_app.surfaces.workspace_ihsan',
    '_bootstrap_tools': 'freeda_app.surfaces.workspace_pages', '_embed_asset': 'freeda_app.surfaces.workspace_pages', '_embed_avatar': 'freeda_app.surfaces.workspace_pages', '_embed_face': 'freeda_app.surfaces.workspace_pages', '_embed_ide': 'freeda_app.surfaces.workspace_pages', '_enable_turn_recovery_page': 'freeda_app.surfaces.workspace_pages', '_home_orb_page': 'freeda_app.surfaces.workspace_pages', '_home_page': 'freeda_app.surfaces.workspace_pages', '_inject_tools': 'freeda_app.surfaces.workspace_pages', 'load_env': 'freeda_app.surfaces.workspace_pages',
    '_oc_compaction_item': 'freeda_app.surfaces.workspace_ocitems', '_oc_error_item': 'freeda_app.surfaces.workspace_ocitems', '_oc_error_text': 'freeda_app.surfaces.workspace_ocitems', '_oc_model': 'freeda_app.surfaces.workspace_ocitems', '_oc_model_label': 'freeda_app.surfaces.workspace_ocitems', '_oc_synthetic_notice': 'freeda_app.surfaces.workspace_ocitems',
    '_OpenCodeTransportError': 'freeda_app.surfaces.workspace_project_service', '_OpenCodeProjectService': 'freeda_app.surfaces.workspace_project_service'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    import sys
    mod = sys.modules.get(__name__)
    if mod is not None:
        return mod
    g = _facade.__globals__

    class _Shim:
        def __getattr__(self, name):
            if name in g:
                return g[name]
            return g["__getattr__"](name)

    return _Shim()
