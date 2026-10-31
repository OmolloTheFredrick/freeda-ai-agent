# Freeda TV → Home Screen Launcher

A 10-foot dashboard for Android TV: Freeda's real orb in the middle, a greeting,
a status panel and six action cards, driven entirely by the TV remote.

```
Mac                                   Android TV
───                                   ──────────
freeda.py / orb_widget.py
  │  ORB_PAGE (ring · dots · face · orbit)
  ▼
scripts/build-launcher-page.mjs
  │  inlines freeda-face.png + freeda-rings.png as data URIs
  │  adds the launcher chrome + D-pad navigation
  ▼
src/launcher/launcherPage.generated.ts
  │
  ▼
Launcher.tsx ── WebView ──▶ LauncherActivity  (opaque, MAIN+HOME, DEFAULT)
                                  ▲
                                  │ Home button
                            Android TV

radio.py ── freedaradio:// ──▶ MainActivity   (transparent, singleTask)
                                  ▲
                                  │ `python radio.py kiss`
```

## Two activities, one app

A launcher and a transparent deep-link overlay cannot be the same activity, so
they are separate:

| Activity | Theme | Intent | Purpose |
| --- | --- | --- | --- |
| `.LauncherActivity` | `AppTheme.Launcher` (opaque) | `MAIN` + `HOME` + `DEFAULT` + `LEANBACK_LAUNCHER` | The home screen. |
| `.MainActivity` | `AppTheme` (translucent) | `freedaradio://play?...` (`VIEW`) | The radio overlay pushed by `radio.py`. |

The leanback launcher filter is moved from `MainActivity` to
`LauncherActivity`, so the app icon in the Google TV apps row opens the home
screen, while the radio overlay stays reachable only through its deep link.

`index.js` registers both React components; `LauncherActivity.kt` asks for
`"launcher"`, `MainActivity.kt` for `"main"`.

## The orb is generated, not copied

`scripts/build-launcher-page.mjs` reads `ORB_PAGE` straight out of
`../orb_widget.py` and reuses it verbatim — the same five canvas layers as the
desktop orb:

| Layer | Content |
| --- | --- |
| `ring` | circuit plates from `freeda-rings.png` |
| `dots` | particle cloud with a live network between the points |
| `face` | Freeda's silhouette from `freeda-face.png`, lit per state |
| `orbit` | tilted comet belts, drawn on top |

The glass-globe layer is turned off via `window.__freedaMobile`, which is what
the phone app already uses. Only three things are added:

1. the two PNGs as `data:` URIs (file:// is blocked from html strings);
2. the launcher chrome (header, greeting, status panel, cards, footer);
3. D-pad navigation, which reports card presses over `postMessage`.

Regenerate after changing `orb_widget.py` or the art:

```bash
npm run build:launcher
```

`npm run prebuild` runs it automatically.

## Build & install

```bash
cd freeda-tv
npm run prebuild                      # regenerates the page + android/
cd android && ./gradlew assembleRelease && cd ..
adb -s 192.168.1.5:5555 install -r android/app/build/outputs/apk/release/app-release.apk
```

Use the **release** APK: the debug variant has no embedded JS bundle and needs a
Metro server, which is useless on a TV.

## Make it the home screen

```bash
adb -s 192.168.1.5:5555 shell cmd package set-home-activity --user 0 \
  com.fredomollo.radiowidget/.LauncherActivity
```

**Revert to the stock Google TV launcher:**

```bash
adb -s 192.168.1.5:5555 shell cmd package set-home-activity --user 0 \
  com.google.android.apps.tv.launcherx/.home.VanillaModeHomeActivity
```

The command only works once the app is installed and declares `HOME`; if it
fails, confirm the component exists with:

```bash
adb -s 192.168.1.5:5555 shell cmd package resolve-activity --brief \
  -a android.intent.action.MAIN -c android.intent.category.HOME
```

### Known limitation on TCL TVs (this set)

On the TCL/RTD51A TV at `192.168.1.5`, `set-home-activity` reports `Success`
and the role/preferred activity really do move to `LauncherActivity`:

```bash
adb shell dumpsys role | grep -A1 android.app.role.HOME
#   holders=com.fredomollo.radiowidget
```

…but the **HOME key still opens the stock Google TV launcher**. TCL overrides
the framework's home dispatch in `com.android.server.policy.TclPhoneWindowManager`:

```
WindowManager: start home ainfo is com.google.android.apps.tv.launcherx reason is startDockOrHome
ActivityTaskManager: START ... cat=[android.intent.category.HOME] flg=... cmp=com.google.android.apps.tv.launcherx/.home.VanillaModeHomeActivity
```

That is a system-policy customization, not a manifest problem, so no adb
command or app-side change can beat it. On this TV, launch the launcher
directly (`adb shell am start -n com.fredomollo.radiowidget/.LauncherActivity`)
or add it to the apps row; a launcher that truly replaces Home needs a set
without that override (or root). The `HOME` intent filter is still correct, so
on a stock Android TV it will work as written above.

## Remote control

Navigation runs inside the page (`scripts/build-launcher-page.mjs`), using
geometry rather than a fixed order, so it survives layout changes:

- arrows move to the nearest focusable in that direction (cards, Settings, mic);
- `Enter`/`DPAD_CENTER` activates;
- the focused element is the one with the `.focused` class, styled to match the
  glass cards.

Cards deliberately carry **no `tabindex`**. With `tabindex="0"` Chromium takes
over D-pad traversal, paints its own gold `:focus` ring on whichever element it
picked, and desyncs from our index. Focus is therefore JS-only: `.focused` for
the ring, plus a `focusin`/`blur()` guard so the browser cannot leave a native
ring behind. Do not add `tabindex` or `:focus` styling back.

If the WebView ever fails to take D-pad focus on another TV, the page exposes
`window.__freedaNav.move(dir)` / `.activate()` so the native side can forward
key events instead.

Card presses arrive in `Launcher.tsx` as
`{ action: 'open', id: 'chat' | 'tasks' | ... }`. Only `settings` is wired to an
intent today (`android.settings.SETTINGS`); the rest are the hook points for
whichever screens get built next.

## Notes

- The weather and schedule panel is placeholder content from the original
  design. Nothing is fetched.
- The desktop keyboard shortcuts (`1`–`4`, `R`/`D`/`O`/`F`/`B`, `V`) still
  exist in the page but are unreachable from a remote.
- No `backdrop-filter` anywhere: blur is expensive on TV GPUs, so the panels use
  gradients, borders and inset shadows instead.
- Back is a no-op in `LauncherActivity` — a home screen must not drop to a blank
  wallpaper.