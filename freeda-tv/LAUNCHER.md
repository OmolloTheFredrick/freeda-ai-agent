# Freeda TV → Home Screen Launcher

A 10-foot dashboard for Android TV: Freeda's real orb in the middle, a greeting,
a status panel and six action cards, driven entirely by the TV remote.

The chrome is **native React Native**; the only thing in a WebView is Freeda
herself. That is one render pass for the whole layout instead of a browser
paint, and the D-pad uses the platform's own focus engine instead of a
hand-rolled index — both of which matter on a TV-class SoC.

```
Mac                                   Android TV
───                                   ──────────
freeda.py / orb_widget.py
  │  ORB_PAGE (ring · dots · face · orbit)
  ▼
scripts/build-orb-page.mjs
  │  inlines freeda-face.png + freeda-rings.png as data URIs
  │  strips the desktop chrome, forces the mobile (no glass globe) mode
  ▼
src/launcher/orb/orbPage.generated.ts
  │
  ▼
src/launcher/orb/OrbLayer.tsx ── WebView ──┐
src/launcher/components/*.tsx ── native ───┼─▶ LauncherActivity  (opaque,
src/launcher/Launcher.tsx ─────────────────┘      MAIN+HOME, DEFAULT)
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
| `.MainActivity` | `AppTheme` (translucent) | `freedaradio://` / `freedamusic://` / `freedavideo://` / `freedamovie://` (`VIEW`) | The media overlay pushed by `freeda-cli` (`freeda tv`, or a trailing `tv`) or opened from Apps. |

The leanback launcher filter is moved from `MainActivity` to
`LauncherActivity`, so the app icon in the Google TV apps row opens the home
screen, while the radio overlay stays reachable only through its deep link.

`index.js` registers both React components; `LauncherActivity.kt` asks for
`"launcher"`, `MainActivity.kt` for `"main"`.

## The orb is generated, not copied

`scripts/build-orb-page.mjs` reads `ORB_PAGE` straight out of
`../orb_widget.py` and reuses it verbatim — the same five canvas layers as the
desktop orb:

| Layer | Content |
| --- | --- |
| `ring` | circuit plates from `freeda-rings.png` |
| `dots` | particle cloud with a live network between the points |
| `face` | Freeda's silhouette from `freeda-face.png`, lit per state |
| `orbit` | tilted comet belts, drawn on top |

The glass-globe layer is turned off via `window.__freedaMobile`, which is what
the phone app already uses. Only four things are changed:

1. the two PNGs as `data:` URIs (file:// is blocked from html strings);
2. `html, body` are made transparent and `#wrap`'s desktop padding removed, so
   the WebView is a see-through hole in the native layout;
3. the desktop chrome (input bar, mode buttons, layer bar, close button) is
   hidden — but kept in the DOM, because the orb script binds to some of it;
4. nothing else. No launcher markup, no navigation, no styling of the orb.

The WebView is sized to the same box the old HTML stage used (40vw × 58vh), so
`R = min(W / 3.7, H * 0.29)` resolves identically and the orb is pixel-for-pixel
the size it was.

Regenerate after changing `orb_widget.py` or the art:

```bash
npm run build:orb
```

`npm run prebuild` runs it automatically.

## Orb performance on TV-class hardware

This TCL set (Amlogic V8-R51AT01, Mali-G31, four weak cores, 1080p at 50 Hz)
drew the orb at **3–4 fps**. The window still presented at the panel rate, so the
orb visibly stuttered while everything else looked fine.

On-device measurement (a temporary probe timing `requestAnimationFrame` and
cycling layers) gave this cost model:

| Operation | Result |
| --- | --- |
| `clearRect` + rAF only | 50 fps |
| full-canvas gradient fill, any blend mode | 50 fps |
| 140 arc fills, or 140 sprite blits | ~50 fps |
| **960 short disjoint stroked segments** | **15 fps (~47 µs each)** |
| **bloom: reading the visible canvas back** | **~55 ms per frame** |

Those last two rows were the whole problem. Draw-call count, fill rate and
gradients are cheap here; many thin stroked segments are not, and reading back
the canvas you are still drawing into forces a full-surface flush.

Result, all four orb layers, measured on the TV:

| Build | fps | frame |
| --- | --- | --- |
| original | 3–4 | ~260–300 ms |
| batched web + orbit, DPR 1, single canvas | 5.3 | 181 ms |
| + footer pulse fixed | 7.3 | 142 ms |
| + bloom replaced with a glow | 13.4 | 24 ms |
| + glow falloff cached as a sprite | **17.4** | **26 ms** |

Per layer without the bloom, for reference: ring 31 fps, face 24 fps, orbit
31 fps.

The synthetic glow is itself two large additive radial gradients (the particle
halo and the bloom stand-in). Rasterising a full-size radial gradient every frame
is not free on this GPU; measuring the page with each glow switched off on device
gave:

| glow config | fps |
| --- | --- |
| both gradients on | 12.6 |
| particle halo off | 16.1 |
| synthetic bloom off | 14.7 |
| neither | 17.4 |

So the two gradient fills cost ~10 ms a frame. The falloff is now baked once into
a 128×128 sprite (`getGlowSprite`) and blitted by `drawGlow` at whatever radius is
needed, which recovers the full 17.4 fps while keeping the look — fills and
stretched blits are cheap, rebuilding a large gradient every frame is not.

What changed in `orb_widget.py`:

- **Bloom** — on the phone/TV build (`MOBILE_ORB_HIDDEN`) the real bloom, which
  reads the canvas back into a 1/5-size buffer, is replaced by additive glow. It
  read as the same haze and cost essentially nothing once the falloff was cached
  as a sprite (see the glow table above). The desktop build still uses the real
  bloom.
- **`WEB_LINKS`** — the particle web is now a 5-nearest-neighbour graph instead
  of an all-pairs radius test, so ~2500 links became a few hundred strokes. This
  applies everywhere, so the web is a little sparser on the desktop too.
- **`WEB_LEVELS` / `ORBIT_LEVELS`** — web links and orbit segments are bucketed
  by brightness and stroked once per level instead of once per segment.
- **`MAX_DPR`** — 1 on the phone/TV build instead of 2. The WebView is upscaled
  by the compositor anyway, so the extra pixels only bought work. Desktop keeps 2.
- **`SINGLE_CANVAS`** — fully faded-in, purely additive layers draw straight into
  the visible canvas instead of their own buffer, saving a full-canvas clear and
  composite each. The ring keeps its buffer, because its band tints use
  `source-over` internally and only match when composited as a whole.

Outside the orb: the footer's "Freeda Online" dot used an `Animated.loop`, which
keeps a Choreographer callback running on every vsync for the life of the screen.
That alone cost about **0.45 of the set's four cores** and starved the WebView. It
now fades on a 1.5 s timer and idles in between.

Tuning knobs, if it needs to go faster (or looks too soft):

| Constant | Effect |
| --- | --- |
| `MAX_DPR` | lower = faster, softer |
| `WEB_LINKS` | fewer = fewer strokes, sparser web |
| `WEB_LEVELS`, `ORBIT_LEVELS` | fewer = fewer strokes, visible banding |
| `SINGLE_CANVAS` | per-layer buffer vs. direct draw |

**Do not** monkey-patch `CanvasRenderingContext2D.prototype.drawImage` to
instrument the page — it crashes the WebView renderer on this device.

### Responsiveness follow-up — 2026-12-05

The owner reported that the face, orbit belts and remote-driven launcher felt
slow. The orb page requests a canvas frame continuously (`orb_widget.py`,
`frame()`), and the earlier device profile could only present about 17 fps with
all effects enabled. The TV WebView was therefore doing heavy work continuously
while the native launcher was also handling D-pad focus and button presses.

The TV build now opts into `TV_ORB_PERF` when `build-orb-page.mjs` generates the
WebView page. That profile lowers the backing resolution to 0.8 DPR, draws 300
instead of 420 sphere particles, uses 96 instead of 140 network dots and fewer
links, and reduces orbit segments/tails and stroke buckets. It also caps canvas
redraws at 24 fps. The phone and desktop pages do not set `__freedaTV`, so they
keep their existing resolution, detail and frame cadence.

Evidence: the earlier TV measurements are above (lines 90–120); the TV flag is
set by `freeda-tv/scripts/build-orb-page.mjs:71–75`, and the profile is applied
in `orb_widget.py:452–456`, `:587`, `:624–628`, `:851–882`, and `:1582–1589`.

This change is intended to leave more device time for D-pad focus and native
button responses while keeping the full-size orb visible. **It has not yet been
measured on the physical TV after the change.** Run `npm run build:orb`, install a
release APK, then compare orb smoothness and remote response on the set before
adjusting the profile further. To roll back the code, revert the performance
commit recorded in `docs/CHANGELOG.md`.

Confirmed on device (2026-12-05): after `npm run build:orb`, `assembleRelease`
and `freeda tv install`, the owner reports the launcher, orb and remote input are
noticeably faster on all fronts. No further profile change is needed yet.

The orb's additive glows (the particle halo and the synthetic bloom) are radial
gradients centred near the middle of the canvas. If their radius reaches past the
canvas edge they get sliced by the WebView's rectangle, which showed up as a
bright square around the face and particles. Both are now clamped so they reach
full transparency inside the view:

```js
const haloR = Math.max(Rr * 0.4 + 1, Math.min(Rr * 2, Math.min(GX, GY, W - GX, H - GY) * 0.98));
```

and blitted from the cached falloff sprite. Verified on device: the canvas edges
are alpha 0 on all four sides and the boundary no longer shows.

## The Apps screen

The **Apps** card opens `AppsScreen.tsx`. It is native React Native — no
WebView, no per-frame canvas — so it relies on the platform's D-pad focus
engine and costs essentially nothing while open.

- `src/launcher/apps.ts` holds the catalog: display name, description,
  categories, Android package or built-in player deep link, badge letter and tint.
- Freeda Movie, Video, Radio and Music are built-in entries. They open the matching
  player activity in a ready state; playback can be sent from Freeda afterward.
- The grid is four columns; the sidebar filters by category and a search box
  narrows by name/description.
- Installed state is resolved at runtime, not baked in. Each tile is probed with
  `IntentLauncher.getApplicationIconAsync`:
  - a `PackageNotFoundException` (`Package not found: ...`) means the app is
    genuinely absent, so the tile reads **please install**;
  - any other failure means the package exists but its icon is not a
    bitmap/adaptive drawable (some TCL and Plex apps), so the tile counts as
    installed and falls back to its badge.
- Android 11+ hides other packages unless they are declared.
  `withLauncherActivity.js` writes explicit `<queries><package .../></queries>`
  entries for the catalog, so the lookup can see YouTube, Netflix, Plex, VLC,
  MovieArk, WatchIt, NBA and TCL Browser. Keep that list in sync with
  `apps.ts`.
- The mini Freeda face at the bottom right is the same `freeda-face.png` the
  desktop workspace and the orb page use, with the particle constellation from
  the desktop face (`mini_orb.py`) behind it: two counter-rotating bands of
  glowing points joined by a proximity web, drawn as static SVG and spun with a
  native-driver transform, so the layer is rasterised once and only the
  compositor turns it. The halo keeps its timer-driven pulse (not
  `Animated.loop`), and the orb WebView is unmounted while this screen is open,
  so neither animation competes with the orb for the frame budget.
- Back returns to the home screen instead of dropping out of the launcher.

On this set the installed apps are YouTube, Netflix, Plex, VLC, MovieArk,
WatchIt, NBA and TCL Browser; Chrome, VS Code, GitHub and Freeda Chat correctly
show **please install**.

## Build & install

```bash
cd freeda-tv
npm run prebuild                      # regenerates the orb page + android/
cd android && ./gradlew assembleRelease && cd ..
adb -s 192.168.1.5:5555 install -r android/app/build/outputs/apk/release/app-release.apk
```

Use the **release** APK: the debug variant has no embedded JS bundle and needs a
Metro server, which is useless on a TV.

## Make it the home screen

On a stock Android TV, the supported way is enough:

```bash
adb -s 192.168.1.5:5555 shell cmd package set-home-activity --user 0 \
  com.fredomollo.radiowidget/.LauncherActivity
```

On **this TCL set** that command reports `Success` and does move the preferred
activity and the `android.app.role.HOME` role to Freeda:

```bash
adb shell dumpsys role | grep -A1 android.app.role.HOME
#   holders=com.fredomollo.radiowidget
```

...but the HOME key still opens `com.google.android.apps.tv.launcherx`, because
`TclPhoneWindowManager.processHome` resolves the HOME intent by **intent-filter
priority**:

```
WindowManager: start home ainfo is com.google.android.apps.tv.launcherx reason is startDockOrHome
```

There are four HOME candidates on the device:

| Package | Priority | What it is |
| --- | --- | --- |
| `com.google.android.apps.tv.launcherx` | 2 | Stock Google TV launcher |
| `com.google.android.tungsten.setupwraith` | 1 | SetupWizard recovery home |
| `com.fredomollo.radiowidget` | 0 | Freeda |
| `com.android.tv.settings` (`FallbackHome`) | -1000 | "No launcher" fallback |

Declaring `android:priority="100"` in Freeda's filter does not help: AOSP
`ComponentResolver.adjustPriority` caps **non-privileged** apps at 0, while the
two system homes keep their priorities. (The attribute is kept in
`withLauncherActivity.js` for a privileged install, but it is not what makes
this work on a normal install.)

Removing the two higher-priority candidates is therefore the only
shell-available fix:

```bash
adb -s 192.168.1.5:5555 shell pm disable-user --user 0 \
  com.google.android.tungsten.setupwraith
adb -s 192.168.1.5:5555 shell pm disable-user --user 0 \
  com.google.android.apps.tv.launcherx
```

The helper does all three steps and prints the resolved HOME activity:

```bash
cd freeda-tv
./scripts/set-default-launcher.sh apply     # Freeda as home
./scripts/set-default-launcher.sh status    # what is disabled / resolved
./scripts/set-default-launcher.sh restore   # stock Google TV launcher
```

Verified on the TCL set: **HOME from any app** and a **cold boot** both land on
Freeda (`start home ainfo is com.fredomollo.radiowidget reason is startDockOrHome`).
Waking from standby returns to Freeda as well.

Notes:

- Disabling `launcherx` removes the Google TV home; Freeda's Apps screen is the
  app browser instead.
- Disabling `setupwraith` removes the SetupWizard's recovery home. The set is
  already provisioned (`device_provisioned=1`, `user_setup_complete=1`), and a
  factory reset restores both packages (it wipes package restrictions).
- A system update may re-enable preinstalled packages; re-run `apply`.
- `pm disable-user` on a **single component** is refused for these system
  packages (`Shell cannot change component state ...`), and `pm hide` needs
  `MANAGE_USERS`, so the package-level disable is the available lever.

## Remote control

Focus is the **platform's own focus engine**, not a JavaScript index:

- each action card, the header's Settings gear and the footer's mic are real
  focusable `Pressable`s, so React Native TV moves between them with the same
  traversal it uses everywhere else;
- `Chat` carries `hasTVPreferredFocus`, so a cold start lands on it;
- `Enter`/`DPAD_CENTER` fires `onPress`, which calls back into `Launcher.tsx`.

This replaced an earlier build that ran spatial navigation *inside* the page
over `.focusable` elements. The page version had to fight Chromium: with
`tabindex="0"` Chromium takes over D-pad traversal, paints its own focus ring,
and desyncs from the JS index. All of that is gone now — there is no navigation
code in the page and no focusable element in it.

### The WebView must not take focus

A WebView is focusable by default, and the orb sits in the middle of the screen.
Without a guard the first D-pad press would move focus into the page and never
come back out. `LauncherActivity.kt` therefore walks the view tree after each
layout pass and sets `isFocusable = false`,
`isFocusableInTouchMode = false` and `FOCUS_BLOCK_DESCENDANTS` on any WebView it
finds. `OrbLayer` also sets `pointerEvents="none"` on its container. If you add
another WebView to this screen, it is covered by the same sweep.

Card presses are handled in `Launcher.tsx`:

| Action | Handler |
| --- | --- |
| `settings` | `android.settings.SETTINGS` |
| `apps` | switches to the Apps screen (`AppsScreen`) |
| `chat` · `tasks` · `files` · `calendar` | logged; the hook points for the screens still to be built |
| `mic` | logged; will become push-to-talk |

## Files

| Path | Role |
| --- | --- |
| `scripts/build-orb-page.mjs` | Builds the orb-only page from `orb_widget.py`. |
| `src/launcher/orb/orbPage.generated.ts` | Generated; ~1.5 MB, mostly the two inlined PNGs. |
| `src/launcher/orb/OrbLayer.tsx` | The single WebView. Nothing but the orb. |
| `src/launcher/Launcher.tsx` | Screen: composes the layers, owns the clock and actions. |
| `src/launcher/theme.ts` | Colours and the `vh()`/`vw()` metrics helper. |
| `src/launcher/components/Icon.tsx` | Inline SVG icons (no icon font to load). |
| `src/launcher/components/Backdrop.tsx` | Vector room: gradient wash, ridges, glow. |
| `src/launcher/components/Header.tsx` | Brand, status icons, Settings gear, clock. |
| `src/launcher/components/Greeting.tsx` | Time-of-day greeting with the waving hand. |
| `src/launcher/components/StatusPanel.tsx` | Weather + schedule card. |
| `src/launcher/components/ActionCards.tsx` | The six-card row and its focus styling. |
| `src/launcher/components/Footer.tsx` | Mic button and the status line. |
| `src/launcher/apps.ts` | App catalog, categories and metadata. |
| `src/launcher/components/AppsScreen.tsx` | The native Apps screen (grid, search, categories). |
| `src/launcher/components/MiniOrb.tsx` | Static mini Freeda face on the Apps screen. |
| `withLauncherActivity.js` | Writes `LauncherActivity.kt`, the theme and the manifest entry. |
| `scripts/set-default-launcher.sh` | Apply/restore Freeda as the TV home. |

## Notes

- **There are no Tailwind, lucide or Google Fonts dependencies.** The original
  design was a CDN page; the launcher uses plain `StyleSheet`, inline SVG paths
  and system fonts, so start-up does not wait on a font or icon webfont.
- **The orb's glow is clamped inside the canvas.** The particle halo and the
  mobile bloom stand-in are additive radial gradients; if their radius reached
  past the canvas edge they were sliced by the WebView's rectangle and showed as
  a square around the orb. Both now fade out inside the visible area
  (`Math.min(GX, GY, W - GX, H - GY) * 0.98`) and are blitted from a cached
  falloff sprite, which also removed their per-frame gradient cost.
- The weather and schedule panel is placeholder content from the original
  design. Nothing is fetched.
- No `backdrop-filter` anywhere: blur is expensive on TV GPUs, so the panels use
  gradients, borders and inset shadows instead.
- Freeda addresses the user by time of day only — never by name.
- Back is a no-op on the home screen — a home screen must not drop to a blank
  wallpaper — and returns from the Apps screen to home.
