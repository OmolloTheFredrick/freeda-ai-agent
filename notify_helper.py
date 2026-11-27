"""Post one macOS banner under a Freeda app identity.

Run this with the interpreter inside a Freeda app bundle (for example
``~/Library/Application Support/Freeda/Freeda Terminal.app/Contents/MacOS/Python``)
so Notification Center shows Freeda's name and icon. ``osascript`` cannot do
that: macOS files its banners under "Script Editor" and shows the pencil.

``NSUserNotification`` is deprecated since macOS 11 but still delivers on
macOS 15, and it is the only way to pick the identity without a signed
notifier. Usage::

    python notify_helper.py "Freeda" "New M-PESA: received 100.00"

Exit codes: 0 delivered, 2 wrong arguments or PyObjC unavailable (the caller
then falls back to ``osascript``).
"""
from __future__ import annotations

import sys


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        return 2
    try:
        from Foundation import NSUserNotification, NSUserNotificationCenter
    except Exception:  # noqa: BLE001 - no PyObjC in this interpreter
        return 2
    note = NSUserNotification.alloc().init()
    note.setTitle_(argv[1])
    note.setInformativeText_(argv[2])
    NSUserNotificationCenter.defaultUserNotificationCenter().deliverNotification_(note)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))