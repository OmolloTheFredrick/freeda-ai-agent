# Freeda TV → radio, music and video

One APK serves all three players. `LauncherActivity` is the 10-foot home screen;
`MainActivity` is a transparent, `singleTask` overlay that the CLI wakes with a
deep link. Closing it exits back to whatever was on screen.

```
freeda-cli/freeda_cli_tv.py
  │  adb shell am start -a VIEW -d <scheme>://play?... -p com.fredomollo.radiowidget
  ▼
MainActivity (MainActivity.tsx → App.tsx)
  ├─ freedaradio:// → src/RadioWidget.tsx   (expo-audio, live stream)
  ├─ freedamusic:// → src/MediaOverlay.tsx  (expo-audio, track with artwork)
  ├─ freedavideo:// → src/MediaOverlay.tsx  (expo-video, full screen)
  └─ freedamovie:// → src/MediaOverlay.tsx  (movie player entry)
```

The Freeda TV Apps screen lists Movie, Video, Radio and Music as separate built-in
players. Opening one shows its ready state; playback can then be sent to that
player from Freeda. The video and movie entries share the same video engine.

## From the CLI

```bash
freeda tv status                  # reachable? app installed?
freeda tv install                 # adb install -r the release APK
freeda tv radio kiss              # station from freeda-tv/radio_local.py
freeda tv music "lofi beats"      # yt-dlp search → playable audio
freeda tv video "big buck bunny"  # yt-dlp search → muxed 720p when available
freeda tv stop                    # close the overlay

freeda radio kiss tv              # same three with a trailing `tv`
freeda music "lofi beats" tv
freeda video "big buck bunny" tv
```

Music/video resolution runs in the project `.venv` (it has `yt-dlp`); radio needs
no resolver. The connection tries `Android.local:5555` (the mDNS name most
Android TV boxes advertise) then `192.168.1.5:5555`; set
`FREEDA_TV_ADDRESS=<ip:5555>` to override.

Before each play the CLI checks the TV first: it only sends `KEYCODE_WAKEUP`
when the panel is off or showing the ambient dream (`HOME` ends the dream), and
only force-starts the app when its process is running but the overlay activity
is gone — a warm overlay receives the new link through `onNewIntent`. Switching
stations while the overlay is open is therefore instant. `freeda tv stop` closes
the overlay without restarting.

A TV in deep standby (not the ambient screensaver) turns its Wi-Fi off, so adb
cannot reach it; wake it with the remote first.

## Deep-link parameters

| Scheme | Parameters |
| --- | --- |
| `freedaradio://play` | `url`, `label`, `station` |
| `freedamusic://play` | `url`, `label`, `artist`, `thumb` |
| `freedavideo://play` | `url`, `audio` (video-only fallback), `label`, `channel`, `thumb`, `hls=1` |
| `freedamovie://play` | `url`, `audio` (video-only fallback), `label`, `channel`, `thumb`, `hls=1` |
| `freedaradio://open`, `freedamusic://open`, `freedavideo://open`, `freedamovie://open` | Opens the corresponding player ready for playback. |
| any scheme `://stop` | closes the overlay without exiting the launcher |

`audio` is only sent when no muxed video rendition exists; the app then plays the
video and the paired audio track together.

## Build & install

`android/` is generated (Continuous Native Generation) and git-ignored. Build
from the config plugins — never by editing `android/` by hand.

```bash
cd freeda-tv
npm run prebuild                       # orb page + expo prebuild --clean

export JAVA_HOME=/opt/homebrew/opt/openjdk@17
export ANDROID_HOME=$HOME/Library/Android/sdk
(cd android && ./gradlew assembleRelease)

adb connect Android.local:5555
adb -s Android.local:5555 install -r \
  android/app/build/outputs/apk/release/app-release.apk
# or: freeda tv install
```

The prebuild applies `withTransparentActivity.js`, which registers all three
schemes and makes `MainActivity` transparent. Use the **release** APK: the debug
variant needs a Metro server.
