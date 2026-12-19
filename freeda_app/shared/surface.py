"""Where the prompt came from, and what the mode means there.

Freeda has several faces: the orb and the workspace on the Mac, the app on the
phone, the terminal, the TV. Each device keeps its own mode, so "what mode are
you in?" has no answer until you know who is asking. A face claims its turns
with :func:`claim`; an unclaimed turn belongs to the Mac, whose mode lives in
``context.py`` and whose UIs are refreshed through ``assistant``.

Everything that used to read ``context.current_mode()`` on Freeda's behalf
(the switch_mode tool, list_all_tools, the turn note in her system prompt)
should read :func:`current_mode` instead, so she never answers for the wrong
device.
"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from typing import Callable, Optional

from freeda_app.runtime import context as ctx

# How each face describes itself to Freeda.
LABELS = {
    "desktop": "Freeda Desktop (the Mac app)",
    "orb": "Freeda's orb on Freeda Desktop",
    "mini": "Freeda's mini orb on Freeda Desktop",
    "workspace": "the Freeda workspace window on Freeda Desktop",
    "phone": "the Freeda app on the phone",
    "tv": "Freeda on the TV",
    "terminal": "the Freeda terminal on Freeda Desktop",
    "telegram": "Freeda on Telegram",
}

# Faces that share one mode: the Mac's windows are all the same device. The
# terminal is deliberately its own device now: it has a Terminal mode that must
# not move the workspace's mode.
DEVICES = {"orb": "desktop", "mini": "desktop", "workspace": "desktop"}

# Short device names for copy like "Running on Freeda Desktop".
DEVICE_NAMES = {
    "desktop": "Freeda Desktop",
    "orb": "Freeda Desktop",
    "mini": "Freeda Desktop",
    "workspace": "Freeda Desktop",
    "phone": "Freeda Mobile",
    "terminal": "Freeda Terminal",
    "tv": "Freeda TV",
    "telegram": "Freeda Telegram",
}

# How a busy face is named in "Waiting for ..." notices.
_BUSY_NAMES = {
    "desktop": "Freeda on the Mac",
    "orb": "Freeda's orb",
    "mini": "Freeda Mini",
    "workspace": "Freeda in the workspace",
    "phone": "Freeda on the phone",
    "terminal": "Freeda on the terminal",
    "tv": "Freeda on the TV",
    "telegram": "Freeda on Telegram",
}


def label_for(face: str) -> str:
    return LABELS.get(face, LABELS["desktop"])


def device_name(face: str) -> str:
    """Short name for a face, e.g. "Freeda Desktop" or "Freeda Mobile"."""
    return DEVICE_NAMES.get(str(face or ""), DEVICE_NAMES["desktop"])


def busy_name(face: str) -> str:
    """How to name the face that holds a folder lock."""
    face = str(face or "")
    return _BUSY_NAMES.get(face, f"Freeda on {device_name(face)}")


def turn_owner(backend: str = "") -> str:
    """Display owner written to the folder lock, e.g.
    "Freeda on the terminal (OpenCode)"."""
    name = busy_name(active().face)
    backend = str(backend or "").strip()
    return f"{name} ({backend})" if backend else name


class Surface:
    """One face of Freeda, and how it reads and writes its own mode."""

    def __init__(self, face: str,
                 read: Optional[Callable[[], str]] = None,
                 write: Optional[Callable[[str], None]] = None,
                 emit: Optional[Callable[[str, dict], None]] = None):
        self.face = face
        self._emit = emit
        self.device = DEVICES.get(face, face)
        self.label = label_for(face)
        self._read = read
        self._write = write

    def mode(self) -> str:
        """The mode of this device (the Mac's own mode when it keeps none)."""
        if self._read is not None:
            try:
                return self._read()
            except Exception:
                pass
        return ctx.current_mode()

    def set_mode(self, mode: str) -> None:
        """Persist ``mode`` for this device and refresh its mode selector."""
        if self._write is not None:
            self._write(mode)
        else:
            _write_desktop_mode(mode)

    def emit(self, name: str, data: dict) -> bool:
        """Push an event to this device's UI. False when it has no channel."""
        if self._emit is None:
            return False
        self._emit(name, data)
        return True

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Surface {self.face}>"


DESKTOP = Surface("desktop")

_CLAIMED: Optional[Surface] = None
# The claim rides a context variable so concurrent turns in one process each
# keep their own face. A turn's tool calls and prompts are handed to threads it
# does not own (``asyncio.to_thread`` / ``run_coroutine_threadsafe`` copy the
# context), so this follows them there. The process-wide value is kept only for
# a caller that never entered a claim, which is why it stays a *fallback*: with
# two turns live it can only name one of them.
_CURRENT: contextvars.ContextVar[Optional[Surface]] = contextvars.ContextVar(
    "freeda_surface", default=None,
)


def set_surface(surface: Optional[Surface]) -> None:
    """Make ``surface`` the owner of this process's turns (None = the Mac)."""
    global _CLAIMED
    _CLAIMED = surface


@contextmanager
def claim(face: str, read: Optional[Callable[[], str]] = None,
          write: Optional[Callable[[str], None]] = None,
          emit: Optional[Callable[[str, dict], None]] = None):
    """Claim the turns running inside this block for one face.

    ``read()`` returns that device's mode and ``write(mode)`` persists it (and
    refreshes its mode selector). A face that shares the Mac's mode, like the
    orb, passes neither. The claim is context-local *and* process-wide: a turn
    hands its tool calls to threads it does not own, so the context follows them
    there, while the process-wide value keeps readers that never entered a claim
    working.
    """
    surface = Surface(face, read, write, emit)
    previous_global = _CLAIMED
    token = _CURRENT.set(surface)
    set_surface(surface)
    try:
        yield surface
    finally:
        _CURRENT.reset(token)
        set_surface(previous_global)


def active() -> Surface:
    """The face that owns this turn.

    A turn's own context wins so concurrent turns never answer for each other;
    only a caller with no claim in its context falls back to the process-wide
    claim, then the Mac.
    """
    surface = _CURRENT.get()
    if surface is not None:
        return surface
    return _CLAIMED or DESKTOP


def current_mode() -> str:
    """The mode of the device this turn came from."""
    return active().mode()


def set_current_mode(mode: str) -> str:
    """Switch the mode of the device this turn came from. Returns the face."""
    surface = active()
    surface.set_mode(mode)
    return surface.face


def turn_note(mode: str, modes: Optional[set] = None) -> str:
    """The line that tells Freeda where she is answering from, and with what.

    It is appended to every system prompt, like the model note, so "where am I,
    what mode am I in, what can I do?" is answered from the live turn instead
    of from whatever the shared transcript happens to remember.
    """
    surface = active()
    active_modes = set(modes) if modes else {mode or "chat"}
    allowed = ctx.combined_tools(active_modes)
    if "code" in active_modes:
        # ``combined_tools`` returns [] for code because Freeda's PyClaw tools
        # are withheld, not because the turn has none: the selected backend
        # (OpenCode, Copilot or Codex) brings its own file and shell tools.
        # The old "no tools" wording contradicted that system prompt and made
        # the code model refuse to run git or read files.
        have = ("You have the code backend's own file and shell tools here — "
                "use them for git, reading and editing files, and running "
                "commands. Freeda's PyClaw tools are simply not attached in "
                "code mode.")
    elif allowed is None:
        have = "You have your full toolset here."
    elif allowed:
        have = "The tools you can call here: " + ", ".join(sorted(allowed)) + "."
    else:
        have = "You have no tools here."
    return ("\n\nSurface note for this turn (authoritative): this prompt came "
            f"from {surface.label}, where you are in '{mode}' mode. {have} "
            "Every device keeps its own mode, so this is where you are right "
            "now, whatever mode any other device is in and whatever earlier "
            "messages in this shared conversation say. When asked where you "
            "are, what mode you are in or what you can do, answer from this "
            "note and never guess.")


def _write_desktop_mode(mode: str) -> None:
    """The Mac's writer: the orb's single mode plus ``pyclaw.json``.

    ``set_single_mode`` maps a base mode onto the orb toggles and carries the
    P5 modes (research / review / voice / guest) that have no toggle shape, so
    a ``switch_mode`` from chat lands on every desktop surface the same way a
    fan tap does. The toggles are the fallback when the assistant has no
    single-mode writer (an older build).
    """
    try:
        from freeda_app.runtime import assistant

        writer = getattr(assistant, "set_single_mode", None)
        if callable(writer):
            writer(mode)
        else:
            assistant.set_modes(*ctx.toggles_for_mode(mode))
        assistant.push_modes()
    except Exception:
        # No in-process UI (e.g. the standalone freeda-tui): write it directly.
        ctx.set_mode(mode)
