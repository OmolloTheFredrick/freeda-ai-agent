# 0083: Banners wear Freeda's name and icon

- Date: 2026-11-27
- Status: accepted
- Source: live verification of 0080/0082 (desktop banner identity)

## Question

Live notices worked, but every banner showed a pencil icon and the label
"Script Editor". Can Freeda's own icon be used without adding a dependency or
a signed helper app?

## Finding

The banner identity comes from the process that posts it, and `osascript`
posts under Script Editor. Evidence: after a `display notification` call the
system preferences store gained `com.apple.ScriptEditor2` and nothing for
Freeda (`~/Library/Preferences/com.apple.ncprefs.plist`), and the owner
photographed the pencil icon.

A banner posted with PyObjC's `NSUserNotification` from a plain interpreter
registers the interpreter's bundle instead — from the bridge's Homebrew
`Python.app` that was `org.python.python` (Python's rocket icon). The same four
lines run with `~/Library/Application Support/Freeda/Freeda Terminal.app/
Contents/MacOS/Python` registered `ai.freeda.terminal`, so the banner carries
Freeda Terminal's name and icon.

`NSUserNotification` is deprecated since macOS 11 but still delivers on
macOS 15.1.1 (verified 2026-11-27). The modern `UNUserNotificationCenter`
replaces it only for code-signed bundles with an `Info.plist` identity.

## Consequence

- `recent_notices.desktop_notify` posts through `notify_helper.py` using the
  first installed Freeda bundle interpreter (`Freeda Terminal.app`,
  `Freeda.app`, `Freeda Workspace.app`), and falls back to `osascript` when no
  bundle or no PyObjC is present.
- The helper exits 2 instead of raising, so a future macOS that removes
  `NSUserNotification` degrades to the pencil rather than to silence.
- Not covered: the banner's icon is the host bundle's icon. The bridge posts as
  "Freeda Terminal"; a workspace-hosted notice posts as "Freeda Workspace".
  A dedicated one-icon notifier app is unnecessary until the label matters.
