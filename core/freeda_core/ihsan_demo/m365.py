"""A local stand-in for the Microsoft 365 surface the demo needs.

Reads the fixture tenant; saves drafts and generated documents locally. It is
deliberately small and mirrors the methods a real Graph adapter would expose
(``messages``, ``calendar``, ``document``, ``save_draft``), so the workflows do
not change when the real adapter replaces it.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from .. import paths
from . import fixtures


class MockM365:
    """The demo tenant. No real Graph, Entra or network call."""

    def __init__(self, root: Optional[Path] = None) -> None:
        self.root = Path(root) if root is not None else fixtures.demo_root()

    def _read(self, name: str) -> Any:
        try:
            return json.loads((self.root / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _write(self, name: str, data: Any) -> None:
        paths.ensure_private_dir(self.root)
        paths.write_private(self.root / f"{name}.json",
                            json.dumps(data, indent=2) + "\n")

    # -- the Graph-shaped surface ------------------------------------------
    def messages(self) -> list[dict[str, Any]]:
        return list(self._read("inbox") or [])

    def message(self, mail_id: str) -> Optional[dict[str, Any]]:
        for mail in self.messages():
            if str(mail.get("id")) == str(mail_id):
                return mail
        return None

    def calendar(self) -> list[dict[str, Any]]:
        return list(self._read("calendar") or [])

    def deadlines(self) -> list[dict[str, Any]]:
        return list(self._read("deadlines") or [])

    def commitments(self) -> list[dict[str, Any]]:
        return list(self._read("commitments") or [])

    def voice_note(self) -> dict[str, Any]:
        return dict(self._read("voice_note") or {})

    def document(self, name: str) -> Optional[dict[str, Any]]:
        return self._read(f"documents/{name}")

    def documents(self) -> list[dict[str, Any]]:
        """Every stored document (the demo's registers source), id from the filename."""
        out: list[dict[str, Any]] = []
        try:
            paths_ = sorted((self.root / "documents").glob("*.json"))
        except OSError:
            return []
        for path in paths_:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                data.setdefault("id", path.stem)
                out.append(data)
        return out

    def write_document(self, name: str, data: Any) -> str:
        self._write(f"documents/{name}", data)
        return f"documents/{name}.json"

    # -- drafts (held for approval) ---------------------------------------
    def drafts(self) -> dict[str, Any]:
        return dict(self._read("drafts") or {})

    def save_draft(self, mail_id: str, body: str, subject: str = "",
                   classification: str = "", external: bool = True) -> dict[str, Any]:
        drafts = self.drafts()
        drafts[str(mail_id)] = {"mail_id": str(mail_id), "subject": subject,
                                "body": body, "status": "draft",
                                "classification": str(classification),
                                "external": bool(external)}
        self._write("drafts", drafts)
        return drafts[str(mail_id)]

    # -- sent (after approval) --------------------------------------------
    def sent(self) -> dict[str, Any]:
        return dict(self._read("sent") or {})

    def mark_sent(self, mail_id: str) -> dict[str, Any]:
        """Move a held draft to 'sent' — only ever called after approval."""
        drafts = self.drafts()
        entry = drafts.pop(str(mail_id), {"mail_id": str(mail_id), "subject": "",
                                          "body": ""})
        entry["status"] = "sent"
        sent = self.sent()
        sent[str(mail_id)] = entry
        self._write("sent", sent)
        self._write("drafts", drafts)
        return entry