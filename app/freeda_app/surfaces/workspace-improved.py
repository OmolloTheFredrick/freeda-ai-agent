"""Freeda Workspace - improved preview.

A *separate*, testable window that renders the redesign in
``workspace_improvements.html`` and wires it to the real ``WorkspaceApi``
bridge, so the owner can try the new layout before switching ``workspace.py``
over to it.

Run it directly:

    python workspace-improved.py

What it reuses from ``workspace.py``
------------------------------------
The improved window reuses ``WorkspaceApi`` for turns, sessions, streaming,
approvals and usage, plus the Dock identity machinery, ``inplace_restart``
geometry and ``load_env``. Its separate ``ImprovedApi`` adapter maps the
mockup's controls onto real bridge calls and owns preview-specific session
history presentation and recovery.

What the adapter wires
----------------------
- composer ``submit`` -> ``ask(text, mode, null)`` and streamed ``text`` /
  ``done`` / ``error`` events into the thread
- the left sidebar -> ``list_sessions`` and ``open_session``; the Projects tab ->
  ``list_projects``, then ``list_project_sessions`` per project, opening the
  project's **Default Session** when it has one, and ``+ New Project`` ->
  ``new_project`` (folder picker -> ``set_code_folder`` -> fresh session)
- the Session Log fold -> the live bridge log (``window.log``), capped at 60 rows
- the speech toggle -> ``toggle_voice``
- the mode dropdown -> ``set_mode`` (the live workspace's gate, including its
  approval card) and the mode passed with the next turn
- window close / minimise -> ``close_window`` / ``minimize_window``
- approvals -> the broker's full payload (title, message, code, meta, question,
  options, fields) answered through ``resolve_approval``

The mode of a session's last turn is remembered per session in
``~/.freeda/workspace_session_modes.json`` and restored when that session is
reopened or the window restarts, so the selector shows the mode the session was
actually used in.

The page is still separate from ``workspace.py`` while it is being evaluated.
It uses the same WorkspaceApi backend and renders prompts, responses, thoughts,
tool calls, notices and approvals as nested, text-first disclosure cards.

Icon set and transparency
-------------------------
The mockup's inline ``ui-ico`` SVGs are swapped for the workspace's Lucide icon
set (the same ``lucide@0.454.0`` CDN the current workspace loads). The window
keeps ``transparent=True`` and a transparent ``html, body``, so the desktop
shows through the gaps exactly as the current workspace does.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Optional

from freeda_app.runtime import inplace_restart
from freeda_app.shared import macos_app
import webview

from freeda_app.surfaces import workspace
from freeda_app.runtime import response_feedback
from freeda_app.surfaces.workspace import WorkspaceApi
from freeda_app.paths import assets_dir, repo_root


HERE = Path(__file__).resolve().parent
SURFACE = "workspace-improved"


# ---------------------------------------------------------------------------
# Dock identity (a separate bundle, so this never collides with workspace.py)
# ---------------------------------------------------------------------------
IDENTITY = macos_app.Identity(
    name="Freeda Workspace Improved",
    bundle_id="ai.freeda.workspace-improved",
    icons=("workspace-icon.png", "freeda-avatar.png"),
    script=__file__,
)




# ---------------------------------------------------------------------------
# API: everything WorkspaceApi has, plus the two window controls
# ---------------------------------------------------------------------------
class ImprovedApi(WorkspaceApi):
    _CAPTURED_CLIENT_EVENTS = frozenset({
        'mode', 'route', 'brain_switch', 'brain_model', 'reasoning',
        'tool_start', 'tool_args', 'tool_end', 'text', 'error', 'notice',
        'model', 'opencode_session', 'prompt_details',
        'delegation_start', 'delegation_end', 'delegation_wait',
    })

    def __init__(self) -> None:
        super().__init__()
        self._prompt_observer = self._capture_prompt_details

    def _on_client_event(self, kind: str, payload: Optional[dict[str, Any]]) -> None:
        super()._on_client_event(kind, payload)
        if kind == 'prompt_details' and isinstance(payload, dict):
            self._capture_prompt_details(payload)
            return
        if kind in self._CAPTURED_CLIENT_EVENTS:
            return
        with self._lock:
            active = self._active and not self._stop
        if active:
            self._emit('activity_event', {'event': str(kind or 'event'),
                                          'payload': dict(payload or {})})

    def _capture_prompt_details(self, detail: dict[str, Any]) -> None:
        # Keep prompt text in the dedicated provenance store (never the live
        # event journal), keyed by the active turn so a failed turn can still
        # restore its disclosure after a restart.
        try:
            from freeda_app.runtime import live_turn
            from freeda_app.runtime import prompt_store

            session = self._live_view_session()
            turns = live_turn.session_history(None, session) if session else []
            current = next((turn for turn in reversed(turns)
                            if str(turn.get("status") or "") == "active"), None)
            if current and current.get("id"):
                prompt_store.append(session, f"turn:{current['id']}", detail)
        except Exception as exc:  # noqa: BLE001 - capture must never break a turn
            print(f"[workspace-improved] prompt details save failed: {type(exc).__name__}", flush=True)
        self._emit("prompt_details", detail)

    # Chat-restoration family: thin delegates over workspace_improved_restore.
    # The leaf is imported inside each call so the module loads identically
    # whether it arrives as a package import or by path (the surface loader).
    @classmethod
    def _merge_project_prompt_details(cls, conv, rows, native_items):
        from freeda_app.surfaces.workspace_improved_restore import _merge_project_prompt_details as impl
        return impl(conv, rows, native_items)

    @staticmethod
    def _restore_failed_chat_activity(data):
        from freeda_app.surfaces.workspace_improved_restore import _restore_failed_chat_activity as impl
        return impl(data)

    @classmethod
    def _restore_missing_project_prompts(cls, conv, rows):
        from freeda_app.surfaces.workspace_improved_restore import _restore_missing_project_prompts as impl
        return impl(conv, rows)

    @classmethod
    def _order_project_turns_from_journal(cls, conv, rows):
        from freeda_app.surfaces.workspace_improved_restore import _order_project_turns_from_journal as impl
        return impl(conv, rows)

    def close_window(self) -> bool:
        win = getattr(self, "_window", None)
        if win is not None:
            win.destroy()
        return True

    def open_git_app(self, path: str) -> dict[str, Any]:
        """Open Freeda's GitHub app with the selected project as its repository."""
        try:
            project = Path(os.path.expanduser(str(path or ""))).resolve()
            if not project.is_dir():
                return {"ok": False, "error": "That project folder is no longer available."}
            script = HERE / "github.py"
            if not script.is_file():
                return {"ok": False, "error": "Freeda Git could not be found."}
            log_dir = Path.home() / ".freeda" / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            env = os.environ.copy()
            env["FREEDA_PROJECT"] = str(project)
            with (log_dir / "github.log").open("ab") as log:
                process = subprocess.Popen(
                    [sys.executable, str(script)], cwd=str(HERE), env=env,
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            threading.Thread(target=process.wait, daemon=True).start()
            return {"ok": True, "project": str(project)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"Could not open Freeda Git: {type(exc).__name__}: {exc}"}

    def minimize_window(self) -> bool:
        win = getattr(self, "_window", None)
        if win is not None:
            win.minimize()
        return True

    def preview_attachment(self, path: str) -> dict[str, Any]:
        """Return a bounded in-window preview for a local attachment."""
        try:
            from freeda_app.runtime import attachments

            target = Path(str(path or "")).expanduser()
            if not target.is_file():
                raise FileNotFoundError(f"{target} is no longer on disk")
            mime = attachments.guess_mime(target.name)
            if mime.startswith("image/"):
                return {"ok": True, **attachments.preview(str(target))}
            if mime == "application/pdf":
                if target.stat().st_size > attachments.MAX_PREVIEW_BYTES:
                    raise ValueError("PDF is too large to preview in the workspace.")
                data = base64.b64encode(target.read_bytes()).decode("ascii")
                return {"ok": True, "mime": mime, "url": f"data:{mime};base64,{data}"}
            if attachments.is_text(target, mime):
                return {"ok": True, "mime": mime, **attachments.text_preview(str(target))}
            return {"ok": False, "error": "This file type opens in its default app."}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def transcribe_dictation(self, audio_base64: str, audio_format: str = "webm") -> dict[str, Any]:
        """Transcribe a short composer recording with Freeda's local ASR worker."""
        path = ""
        try:
            raw = base64.b64decode(str(audio_base64 or ""), validate=True)
            if not raw:
                raise ValueError("The recording is empty.")
            if len(raw) > 15 * 1024 * 1024:
                raise ValueError("The recording is too large to transcribe.")
            suffix = re.sub(r"[^a-z0-9]", "", str(audio_format or "webm").lower())[:8] or "webm"
            fd, path = tempfile.mkstemp(prefix="freeda-dictation-", suffix="." + suffix)
            with os.fdopen(fd, "wb") as audio_file:
                audio_file.write(raw)
            result = subprocess.run(
                [sys.executable, str(HERE.parent / "workers" / "transcribe_mobile.py"), path],
                capture_output=True, text=True, timeout=180, check=False,
            )
            if result.returncode:
                detail = (result.stderr or result.stdout or "Local transcription failed.").strip()
                raise RuntimeError(detail[-400:])
            return {"ok": True, "text": result.stdout.strip()}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        finally:
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass

    def save_response_feedback(self, feedback_id: str, rating: str,
                               session: str = "", mode: str = "",
                               model: str = "") -> dict[str, Any]:
        """Persist a response rating without storing prompt or answer text."""
        try:
            result = response_feedback.save(
                feedback_id, rating, session=session, mode=mode, model=model,
            )
            return {"ok": True, **result}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_response_feedback(self, feedback_ids: list[str]) -> dict[str, str]:
        """Restore ratings for the currently rendered sliding transcript window."""
        try:
            return response_feedback.get_many(list(feedback_ids or [])[:1000])
        except Exception:
            return {}

    # -- per-session mode ---------------------------------------------------
    def _mode_key(self) -> str:
        """The store key of the session the next turn will be recorded in.

        Same precedence as ``WorkspaceApi._open_session``: a resumed chat
        transcript first, then the open project conversation, then the chat file
        the client is still holding (a restart resumes it before any click).
        """
        title = str(getattr(self, "_chat_title", "") or "")
        if title:
            return _facade()._session_key("chat", title)
        conv = str(getattr(self, "_open_conv", "") or "")
        if conv:
            return _facade()._session_key("code", conv)
        try:
            client = self._client()
            path = client.active_session_path() if client is not None else ""
        except Exception:
            path = ""
        return _facade()._session_key("chat", Path(path).name if path else "")

    def _remember_mode(self, mode: str) -> None:
        _facade().remember_session_mode(self._mode_key(), mode)

    def _restore_mode(self, key: str) -> None:
        """Tell the page the mode this session was last used in.

        A restore never re-runs ``set_mode``: the gate exists to warn before a
        *switch* rewrites a live session, and coming back to a session's own mode
        is not a switch.
        """
        stored = _facade().stored_session_mode(key, "")
        if stored:
            self._emit("mode", {"mode": stored})

    def ask(self, text: str, mode: str, files: Optional[list] = None) -> dict[str, bool]:
        """Remember the turn's mode, then start it for the preview composer."""
        self._remember_mode(mode)
        super().ask(text, mode, files)
        return {"ok": True}

    def set_mode(self, mode: str) -> dict[str, Any]:
        """The live workspace's mode gate, plus remembering a successful switch."""
        result = super().set_mode(mode)
        if isinstance(result, dict) and result.get("ok"):
            self._remember_mode(str(result.get("mode") or mode))
        return result

    def open_session(self, name: str, cursor: int = 0) -> dict[str, Any]:
        data = super().open_session(name, cursor)
        if isinstance(data, dict) and data.get("ok", True):
            self._restore_mode(_facade()._session_key("chat", name))
        return data

    def open_project_session(self, session_id: str, folder: str = "") -> dict[str, Any]:
        data = super().open_project_session(session_id, folder)
        if isinstance(data, dict) and data.get("ok"):
            conv = str(data.get("conversation") or "")
            if not conv:
                conv = str(session_id or "")
                prefix = getattr(WorkspaceApi, "_CONV_PREFIX", "conv:")
                if conv.startswith(prefix):
                    conv = conv[len(prefix):]
            if conv:
                try:
                    from freeda_app.runtime import code_backend

                    rows = code_backend.read_turns(conv)
                    rows = self._restore_missing_project_prompts(conv, rows)
                    rows = self._recover_lost_turn(conv, rows)
                    rows = self._order_project_turns_from_journal(conv, rows)
                    try:
                        from freeda_app.runtime import live_turn
                        from freeda_app.runtime import prompt_store
                        captured = prompt_store.load(conv)
                        for snapshot in live_turn.session_history(None, conv):
                            detail = captured.get(f"turn:{snapshot.get('id')}")
                            prompt = self._history_text_key(snapshot.get("prompt"))
                            if not detail or not prompt:
                                continue
                            for row in rows:
                                if row.get("role") != "user" or row.get("prompt_details"):
                                    continue
                                key = self._history_text_key(row.get("content"))
                                if key and (key == prompt or (len(key) >= 48 and key in prompt)
                                            or (len(prompt) >= 48 and prompt in key)):
                                    row["prompt_details"] = detail
                                    break
                    except Exception as exc:  # noqa: BLE001 - optional history metadata
                        print(f"[workspace-improved] prompt history merge failed: {type(exc).__name__}", flush=True)
                    # The base loader also reads OpenCode's native transcript,
                    # where legacy turns may still contain the full prompt even
                    # if the canonical row was written before prompt capture.
                    # Preserve those details when this improved view rebuilds
                    # the page from canonical rows, then backfill the canonical
                    # log so mobile and future desktop opens see the same data.
                    native_items = list(data.get("items") or [])
                    needs_native = any(
                        row.get("role") == "user"
                        and str(row.get("backend") or "") == "opencode"
                        and (not isinstance(row.get("prompt_details"), dict)
                             or (not str(row["prompt_details"].get("system_prompt") or "").strip()
                                 and "not saved" in str(row["prompt_details"].get("system_note") or "").lower()
                                 and not row["prompt_details"].get("native_recovery_checked")))
                        for row in rows)
                    if needs_native:
                        try:
                            slot = ((code_backend._load_sessions().get(conv) or {}).get("backends") or {}).get("opencode") or {}
                            native_id = str(slot.get("session") or "")
                            if native_id:
                                from freeda_app.surfaces import workspace as _workspace
                                service = getattr(self, "_opencode_projects", None) or _workspace._OpenCodeProjectService()
                                first_page = service.session_transcript(native_id)
                                native_items = list(first_page.get("items") or [])
                                cursor = int(first_page.get("cursor") or 0)
                                has_more = bool(first_page.get("has_more"))
                                seen_cursors: set[int] = set()
                                older_items: list[dict[str, Any]] = []
                                while has_more and cursor not in seen_cursors:
                                    seen_cursors.add(cursor)
                                    older = service.transcript_page(native_id, cursor)
                                    older_items.extend(older.get("items") or [])
                                    next_cursor = int(older.get("cursor") or 0)
                                    has_more = bool(older.get("has_more"))
                                    if next_cursor == cursor:
                                        break
                                    cursor = next_cursor
                                native_items = older_items + native_items
                        except Exception as exc:  # noqa: BLE001 - provider history is optional
                            print(f"[workspace-improved] native prompt backfill unavailable: {type(exc).__name__}", flush=True)
                    rows = self._merge_project_prompt_details(conv, rows, native_items)
                    code_backend.backfill_prompt_details(conv, native_checked=True)
                    # Reload the migrated metadata so the current page and the
                    # next desktop/mobile open render an identical disclosure.
                    persisted = code_backend.read_turns(conv)
                    if persisted:
                        recovered_keys = {(str(row.get("backend") or ""),
                                           str(row.get("role") or ""),
                                           self._history_text_key(row.get("content")))
                                          for row in rows}
                        for row in persisted:
                            if row.get("role") == "user" and row.get("prompt_details"):
                                key = (str(row.get("backend") or ""), "user",
                                       self._history_text_key(row.get("content")))
                                if key in recovered_keys:
                                    target = next((candidate for candidate in rows
                                                   if candidate.get("role") == "user"
                                                   and self._history_text_key(candidate.get("content")) == key[2]
                                                   and not candidate.get("prompt_details")), None)
                                    if target:
                                        target["prompt_details"] = row["prompt_details"]
                    if rows:
                        page = self._conversation_page(rows, conversation=conv)
                        session = data.get("session") if isinstance(data.get("session"), dict) else {}
                        title = str(session.get("title") or " ".join(
                            next((str(row.get("content") or "") for row in rows
                                  if row.get("role") == "user"), "").split())[:80])
                        data.update({
                            "session": {
                                "id": getattr(WorkspaceApi, "_CONV_PREFIX", "conv:") + conv,
                                "title": title,
                            },
                            "items": page["items"],
                            "cursor": page["cursor"],
                            "has_more": page["has_more"],
                            "loaded_messages": page["loaded_messages"],
                            "conversation": conv,
                        })
                except Exception as exc:  # noqa: BLE001 - keep native page fallback
                    print(f"[workspace-improved] project recovery {conv}: {exc}", flush=True)
            self._restore_mode(_facade()._session_key("code", conv))
        return data

    # -- remembered view and per-item reader panels -------------------------
    def ui_state_get(self) -> dict[str, str]:
        from freeda_app.surfaces import workspace_improved_item_panel as panel

        return panel.ui_state_get(self)

    def ui_state_set(self, key: str = "", value: str = "") -> bool:
        from freeda_app.surfaces import workspace_improved_item_panel as panel

        return panel.ui_state_set(self, key, value)

    def assist_ask(self, sid: str = "", text: str = "", context: str = "",
                   selection: str = "", kind: str = "item") -> dict[str, Any]:
        from freeda_app.surfaces import workspace_improved_item_panel as panel

        return panel.assist_ask(self, sid, text, context, selection, kind)

    def assist_stop(self, sid: str = "") -> bool:
        from freeda_app.surfaces import workspace_improved_item_panel as panel

        return panel.assist_stop(self, sid)

    def assist_close(self, sid: str = "") -> bool:
        from freeda_app.surfaces import workspace_improved_item_panel as panel

        return panel.assist_close(self, sid)

    def inbox_message(self, ref: Any = None) -> dict[str, Any]:
        from freeda_app.surfaces import workspace_improved_item_panel as panel

        return panel.inbox_message(self, ref)

    def sync_state(self) -> None:
        """Populate the page and bring back the active session's own mode."""
        super().sync_state()
        self._restore_mode(self._mode_key())

    # -- new project --------------------------------------------------------
    def new_project(self, path: str = "") -> dict[str, Any]:
        """Choose a folder and start a fresh session in it.

        The button below the project cards is the only caller. A folder picked
        here becomes the code folder, exactly as ``set_code_folder`` does it; the
        conversation list then shows the new session once its first turn runs.
        """
        folder = str(path or "").strip()
        if not folder:
            win = getattr(self, "_window", None)
            if win is None:
                return {"ok": False, "error": "No window is open to choose a folder."}
            try:
                dialog = getattr(webview, "FileDialog", None)
                kind = getattr(dialog, "FOLDER", None) or webview.FOLDER_DIALOG
                picked = win.create_file_dialog(kind)
            except Exception as exc:  # noqa: BLE001 - a cancel is not a crash
                return {"ok": False, "error": f"Could not open the folder picker: {exc}"}
            if isinstance(picked, (list, tuple)):
                picked = picked[0] if picked else ""
            folder = str(picked or "").strip()
            if not folder:
                return {"ok": False, "error": ""}
        try:
            expanded = Path(folder).expanduser()
            if not expanded.is_dir():
                return {"ok": False, "error": f"{folder} is not a folder."}
            folder = str(expanded)
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        result = self.set_code_folder(folder)
        if isinstance(result, dict) and result.get("error"):
            return {"ok": False, "error": str(result.get("error"))}
        self.new_session()
        self._remember_mode("code")
        self._log(f"new project: {folder}")
        return {"ok": True, "path": folder, "name": Path(folder).name}

    def context_info(self, mode: str = "") -> dict[str, Any]:
        """Real context-window gauge for the right panel.

        The limit comes from the model the next turn will use; the used count
        comes from the active Freeda transcript's last recorded turn, when one
        exists. Falls back to the model's window with zero used.
        """
        info: dict[str, Any] = {}
        try:
            info = self.model_info(mode) or {}
        except Exception as exc:  # noqa: BLE001 - a widget never fails
            print(f"[workspace-improved] context model: {exc}", flush=True)
        provider = str(info.get("provider") or "")
        model = str(info.get("model") or "")
        used = 0
        tps = 0.0
        try:
            from freeda_app.runtime import freeda_sessions as sessions
            from freeda_app.runtime import usage_metrics

            client = self._client()
            path = client.active_session_path() if client is not None else ""
            if path:
                sid = str(sessions.describe(Path(path)).get("id") or "")
                if sid:
                    gauge = usage_metrics.session_context("freeda", sid) or {}
                    used = int(gauge.get("used") or 0)
                    tps = float(gauge.get("tps") or 0.0)
                    provider = str(gauge.get("provider") or provider)
                    model = str(gauge.get("model") or model)
        except Exception as exc:  # noqa: BLE001 - a widget never fails
            print(f"[workspace-improved] context usage: {exc}", flush=True)
        try:
            from freeda_app.runtime import context_utils

            return context_utils.context_info(provider, model, used, tps=tps)
        except Exception as exc:  # noqa: BLE001
            return {"used": used, "limit": 0, "tps": tps, "error": str(exc)}


def main() -> None:
    # Voice starts off whatever .env says; the orb's speaker toggle turns it on.
    os.environ["FREEDA_TTS"] = "0"
    IDENTITY.adopt(sys.argv[1:])
    IDENTITY.prepare()

    if not _facade().SOURCE.is_file():
        raise SystemExit(f"workspace-improved: missing design file {_facade().SOURCE}")

    print("Starting Freeda Workspace (improved preview)...", flush=True)

    from freeda_app.runtime import assistant
    from freeda_app.runtime.local_qwen_client import LocalLMClient

    try:
        client = LocalLMClient()
    except Exception as exc:  # noqa: BLE001 - let the bridge surface it
        print(f"[workspace-improved] model client failed to start: {exc}", flush=True)
        client = None
    assistant.configure(client=client, orb_window=lambda: None)

    page = _facade().build_page()
    api = ImprovedApi()
    geo = {"width": 1280, "height": 850}
    geo.update(inplace_restart.saved_geometry(SURFACE))
    window = webview.create_window(
        "Freeda Workspace (Improved Preview)",
        html=page,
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
    inplace_restart.track(lambda: (window.x, window.y, window.width, window.height))
    inplace_restart.install(SURFACE, entry=__file__,
                            before_restart=api.finish_live_turns_for_restart)
    webview.start(IDENTITY.on_gui_ready, debug=False)



# Re-exported lazily (PEP 562): keeps the leaf importable on its own.
_LEAF_NAMES = {'MODE_STORE': 'freeda_app.surfaces.workspace_improved_page', 'MODE_STORE_MAX': 'freeda_app.surfaces.workspace_improved_page', 'VALID_MODES': 'freeda_app.surfaces.workspace_improved_page', '_APPROVAL_CSS': 'freeda_app.surfaces.workspace_improved_page', '_BRIDGE_JS': 'freeda_app.surfaces.workspace_improved_page', '_LUCIDE': 'freeda_app.surfaces.workspace_improved_page', '_ORB_CSS': 'freeda_app.surfaces.workspace_improved_page', '_ORB_JS': 'freeda_app.surfaces.workspace_improved_page', '_SVG_RE': 'freeda_app.surfaces.workspace_improved_page', '_TRANSPARENCY_CSS': 'freeda_app.surfaces.workspace_improved_page', '_approval_dialog_markup': 'freeda_app.surfaces.workspace_improved_page', '_data_uri': 'freeda_app.surfaces.workspace_improved_page', '_embed_ide': 'freeda_app.surfaces.workspace_improved_page', '_freeda_avatars': 'freeda_app.surfaces.workspace_improved_page', '_lucide_icons': 'freeda_app.surfaces.workspace_improved_page', '_modes_path': 'freeda_app.surfaces.workspace_improved_page', '_norm_svg': 'freeda_app.surfaces.workspace_improved_page', '_replace_hologram': 'freeda_app.surfaces.workspace_improved_page', '_session_info_icons': 'freeda_app.surfaces.workspace_improved_page', '_session_key': 'freeda_app.surfaces.workspace_improved_page', '_session_log_hook': 'freeda_app.surfaces.workspace_improved_page', 'read_ui_state': 'freeda_app.surfaces.workspace_improved_item_panel', 'write_ui_state': 'freeda_app.surfaces.workspace_improved_item_panel', 'build_page': 'freeda_app.surfaces.workspace_improved_page', 'read_session_modes': 'freeda_app.surfaces.workspace_improved_page', 'remember_session_mode': 'freeda_app.surfaces.workspace_improved_page', 'stored_session_mode': 'freeda_app.surfaces.workspace_improved_page', 'write_session_modes': 'freeda_app.surfaces.workspace_improved_page'}


_LEAF_NAMES['SOURCE'] = 'freeda_app.surfaces.workspace_improved_page'


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    """This module as a module-like object. The surface loader brings this file
    in by path without a sys.modules entry, so fall back to a shim over the
    module's own globals (the same dict monkeypatching writes to), delegating
    misses to the PEP 562 re-export."""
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


if __name__ == "__main__":
    workspace.load_env()
    main()
