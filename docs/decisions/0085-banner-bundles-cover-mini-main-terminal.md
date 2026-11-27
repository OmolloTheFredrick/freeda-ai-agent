# 0085: Banners cover Mini, main and Terminal

- Date: 2026-11-27
- Status: accepted
- Source: owner asked that notifications cover Freeda Mini and Freeda main as
  well as Freeda Terminal

## Question

Which installed Freeda bundles should the notifier try, so a banner can be sent
from any Freeda surface (Mini, main, Terminal, Workspace) and still show the
portrait?

## Finding

- Every bundle under `~/Library/Application Support/Freeda/` is a copy of the
  same relocatable Python applet (`macos_app.py`), so any of their interpreters
  can run `notify_helper.py`.
- `Freeda.app` (main) and `Freeda Mini.app` declare the same identity
  `ai.freeda.mini` and ship the same portrait `app.icns`; their two files are
  byte-identical to each other (md5 `dfeb540eb8bf843ebe8ef6e9664440f0`,
  verified 2026-11-27). That icns is an `ic12` container that renders the blue
  face portrait. (Correction to 0084: the portrait `app.icns` is not
  byte-identical to `freeda-avatar.png`; the md5s differ, they only depict the
  same face.)
- `Freeda Terminal.app` (`ai.freeda.terminal`) and `Freeda Workspace.app`
  (`ai.freeda.workspace`) carry their own glyphs.
- Both banner identities are already registered in
  `~/Library/Preferences/com.apple.ncprefs.plist`, so covering all four bundles
  needs no new permission.

## Consequence

- `recent_notices._NOTIFIER_BUNDLES` is `("Freeda.app", "Freeda Mini.app",
  "Freeda Terminal.app", "Freeda Workspace.app")`: the two portrait bundles
  first, then the others so a machine with only one still gets a Freeda-branded
  banner rather than the `osascript` pencil.
- A machine with only `Freeda Mini.app` now posts the face instead of falling
  through to the Terminal glyph. Mini and main share `ai.freeda.mini`, so
  Notification Center files both under one identity.
- The banner identity is fixed by the bundle that posts, not by the surface the
  notice came from; `recent_notices.desktop_notify` remains the single emitter.
