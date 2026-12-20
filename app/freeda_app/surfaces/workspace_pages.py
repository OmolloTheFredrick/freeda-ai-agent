"""Workspace page assembly and tool bootstrap helpers.
Extracted from ``workspace``; facade-routed."""
from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.workspace") or sys.modules.get("workspace")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.workspace", fromlist=["x"])


def load_env(path: Optional[Path] = None) -> None:
    """Load the project ``.env`` into this process, with the file winning.

    A standalone window (``python workspace.py``, including the spawn from
    Freeda's app tool) inherits the environment of whatever launched it, and a
    long-lived parent can hand it a stale environment. Reading ``.env`` here
    keeps workspace config -- such as ``FREEDA_TURN_RECOVERY_UI`` -- in step with
    the file, matching ``mobile_bridge.py``. ``freeda.py`` already loads ``.env``
    before importing this module in-process, so that path is unchanged; tests
    import the module (they never run it as ``__main__``), so they keep their
    isolated environment.
    """
    from dotenv import load_dotenv

    load_dotenv(path or Path(__file__).with_name(".env"), override=True)


def _embed_asset(html: str, filename: str, needle: Optional[str] = None,
                 mime: Optional[str] = None, replace: str = "{uri}") -> str:
    """Inline a local image as a data URI in ``html``.

    pywebview renders a raw HTML string without a base URL, so relative asset
    paths never resolve. ``needle`` (default: the bare filename) is what gets
    replaced, so callers can scope the substitution to avoid bloating comments.
    ``replace`` is the template written in its place: ``{uri}`` becomes the data
    URI, letting callers keep surrounding markup (such as ``src="..."``) intact.
    A missing file is left untouched; callers keep a fallback for that case.
    """
    from freeda_app.paths import asset_path

    path = asset_path(filename) or Path(__file__).with_name(filename)
    if not path.is_file():
        return html
    if mime is None:
        mime = {
            ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp", ".gif": "image/gif", ".svg": "image/svg+xml",
        }.get(path.suffix.lower(), "application/octet-stream")
    try:
        data = base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError:
        return html
    uri = f"data:{mime};base64,{data}"
    return html.replace(needle or filename, replace.format(uri=uri))


def _embed_face(html: str) -> str:
    """Inline ``freeda-face.png`` so the orb face survives ``html=`` loading."""
    return _embed_asset(html, "freeda-face.png",
                        needle='src="freeda-face.png"', replace='src="{uri}"')


def _embed_avatar(html: str) -> str:
    """Inline ``freeda-avatar.jpg`` so the chat avatar survives ``html=`` loading."""
    return _embed_asset(html, "freeda-avatar.jpg")


def _home_page() -> str:
    """The static homepage HTML (``_HOME_PAGE_FILE``), read once.

    Shown in the workspace's own Home view (an iframe over the centre column),
    not a separate window.
    """
    if _facade()._HOME_PAGE is None:
        try:
            _facade()._HOME_PAGE = (_facade().assets_dir() / _facade()._HOME_PAGE_FILE).read_text(
                encoding="utf-8")
        except OSError:
            _facade()._HOME_PAGE = (
                "<!doctype html><meta charset='utf-8'>"
                "<body style='background:#061634;color:#e2e8f0;"
                "font-family:Inter,sans-serif;padding:2rem'><h1>Freeda Home</h1>"
                f"<p>{_facade()._HOME_PAGE_FILE} is missing.</p></body>")
    return _facade()._HOME_PAGE


def _home_orb_page() -> str:
    """The mini orb's orb-only page, base64 for the Home card's orb iframe.

    ``home_html()`` puts this in a ``data-`` attribute; the page's own script
    decodes it into the iframe's ``srcdoc``, so the launcher orb and the Home
    card orb are one implementation (``mini_orb.ORBCARD_PAGE``). Base64 keeps a
    script document out of the HTML text (the page has no prompt box), and the
    attribute stays inert. Empty when the launcher module is unavailable, so the
    Home view still renders without its orb.
    """
    import base64

    try:
        from freeda_app.surfaces import mini_orb

        return base64.b64encode(mini_orb.ORBCARD_PAGE.encode("utf-8")).decode("ascii")
    except Exception:  # noqa: BLE001 - the Home view must render without the orb
        return ""


def _bootstrap_tools() -> list[dict[str, Any]]:
    """Fallback tool list for the UI, built from ``freeda_tools.json``.

    The live list (discovered ∩ allowed) arrives from the bridge; this only
    fills the gap before that first response and in mock mode. Deriving it from
    the config keeps the page in step with whatever the user has edited.
    """
    try:
        from freeda_app.runtime import context as ctx

        ctx.reload_tool_config()
        membership: dict[str, set[str]] = {}
        for mode in ctx.VISIBLE_MODES:
            names = ctx.MODE_TOOL_NAMES.get(mode)
            if names is None:
                continue
            for name in names:
                membership.setdefault(name, set()).add(mode)
        every = set(membership) | set(ctx.TOOL_META)
        if ctx.MODE_TOOL_NAMES.get("work") is None:
            for name in every:
                membership.setdefault(name, set()).add("work")
        out: list[dict[str, Any]] = []
        for name in sorted(every):
            meta = ctx.TOOL_META.get(name, {})
            out.append({
                "name": name,
                "cmd": meta.get("cmd", ""),
                "desc": meta.get("desc", ""),
                "source": meta.get("source", ""),
                "modes": sorted(membership.get(name, set())),
            })
        return out
    except Exception as exc:  # pragma: no cover - page must still load
        print(f"[workspace] tool bootstrap failed: {exc}", flush=True)
        return []


def _inject_tools(html: str) -> str:
    """Replace the ``/*FREEDA_TOOLS*/[]`` placeholder with the config-derived list."""
    payload = json.dumps(_bootstrap_tools())
    return html.replace("/*FREEDA_TOOLS*/[]", payload, 1)


def _embed_ide(html: str) -> str:
    """Inline the IDE page into a hidden textarea; the overlay iframe loads it on demand."""
    import html as _html

    try:
        from freeda_app.surfaces import ide

        source = _html.escape(ide.PAGE, quote=False)
    except Exception as exc:  # pragma: no cover - the workspace must still load
        print(f"[workspace] IDE page unavailable: {exc}", flush=True)
        source = ""
    return html.replace("__FREEDA_IDE_PAGE__", source, 1)


def _enable_turn_recovery_page(html: str) -> str:
    """Install the recovery block (default off, behind FREEDA_TURN_RECOVERY_UI).

    The card starts with Continue and Retry greyed out; a status check swaps in
    the same block with them enabled once the host confirms the previous turn
    stopped.
    """
    try:
        from freeda_app.runtime import turn_recovery

        if not turn_recovery.enabled():
            return html
        from freeda_app.runtime.turn_recovery_component import extra_actions_css, recovery_action_script

        html = html.replace("</style>", extra_actions_css() + "\n</style>", 1)
        host = "window.FREEDA_TURN_RECOVERY_ENABLED = true;\n" + recovery_action_script() + r"""
        window.addEventListener('freeda:recovery-action', async function (event) {
          const detail = event.detail || {};
          const action = detail.action;
          const turnId = detail.turnId;
          if (!action || !turnId) return;
          const button = Array.from(document.querySelectorAll('[data-recovery-action="' + action + '"]'))
            .find((item) => item.dataset.turnId === turnId);
          if (!button || button.disabled) return;
          const block = button.closest('.freeda-extra-actions');
          const status = block && block.querySelector('.freeda-extra-actions__state');
          button.disabled = true;
          if (status) {
            status.textContent = action === 'check_status'
              ? 'Checking the saved turn status...'
              : 'Starting the next turn...';
          }
          try {
            const result = await bridgeCall('turn_recovery_action', turnId, action);
            // A status check swaps the whole block so the newly allowed
            // buttons arrive enabled, carrying the state line the host chose.
            if (action === 'check_status' && result && result.html && block) {
              const parent = block.parentElement;
              block.outerHTML = result.html;
              if (window.FreedaRecoveryDecorate && parent)
                window.FreedaRecoveryDecorate(parent);
              return;
            }
            if (result && result.started) {
              // The new turn's own events take over from here.
              if (block) block.remove();
              return;
            }
            if (status) status.textContent = (result && result.message) || 'That action could not run.';
          } catch (_) {
            if (status) status.textContent = 'That action could not run.';
          } finally {
            button.disabled = false;
          }
        });
        """
        # Put the optional handler before the page's main inline script. The
        # main script remains the last block (used by diagnostics and tests),
        # and its later bridge definitions are ready before a user can click.
        main_script = html.rfind("<script>")
        if main_script >= 0:
            return (html[:main_script] + "<script>" + host + "</script>\n"
                    + html[main_script:])
        return html.replace("</body>", "<script>" + host + "</script>\n</body>", 1)
    except Exception as exc:  # pragma: no cover - optional UI must never block startup
        print(f"[workspace] recovery UI unavailable: {type(exc).__name__}", flush=True)
        return html

