# 0084: Banners wear Freeda's portrait, not the terminal glyph

- Date: 2026-11-27
- Status: accepted
- Source: live verification of 0083 (the owner asked for the portrait icon)

## Question

0083 gave banners a Freeda identity, but the chosen bundle was
`Freeda Terminal.app`, so the banner carried the terminal glyph. One of the
installed Freeda bundles already has the portrait used in chat
(`freeda-avatar.png`). Can that bundle post the banner instead, without a new
app, a new bundle id, or another notification permission?

## Finding

- Every Freeda bundle under `~/Library/Application Support/Freeda/` is a copy
  of the same relocatable Python applet (`macos_app.py`), so any of their
  interpreters can run `notify_helper.py`.
- `Freeda.app` declares `CFBundleDisplayName` `Freeda`,
  `CFBundleIdentifier` `ai.freeda.mini`, and its `Contents/Resources/app.icns`
  is byte-identical (md5 `dfeb540e…`) to the portrait that `freeda-avatar.png`
  supplies to chat rows. `Freeda Terminal.app` (`ai.freeda.terminal`) carries
  the terminal glyph and `Freeda Workspace.app` the workspace glyph.
- The `ai.freeda.mini` identity is already registered for banners:
  `~/Library/Preferences/com.apple.ncprefs.plist` lists it with `auth` 7 and
  flags `0x280200e`, the same values as `ai.freeda.terminal`. No new permission
  is needed.
- Live: with `_NOTIFIER_BUNDLES` starting at `Freeda.app`,
  `recent_notices._post_freeda_banner("Freeda", "Portrait check — …")` returned
  True, and Notification Center recorded record 20743 under `ai.freeda.mini`
  with `presented = 1, style = 1` (read from
  `~/Library/Group Containers/group.com.apple.usernoted/db2/db`).
- Caveat: the very first post under a bundle id that the system has not yet
  registered is stored but not presented (record 20736, `presented = 0`); the
  next one is presented (record 20738). On a machine that has never shown a
  banner for `ai.freeda.mini`, the first notice can be silent once.

## Consequence

- `recent_notices._NOTIFIER_BUNDLES` prefers `Freeda.app`, then
  `Freeda Terminal.app`, then `Freeda Workspace.app`. The banner is titled
  "Freeda" and shows the portrait.
- The Terminal and Workspace bundles stay as fallbacks so a machine without
  `Freeda.app` still gets a Freeda-branded banner rather than the `osascript`
  pencil; those banners use that bundle's icon.
- `osascript` remains the last resort. The helper's exit codes are unchanged.
