# Freeda Radio → Android TV

A transparent Android TV widget that a mini-player-looking overlay renders when
`radio.py` pushes a station to it over adb.

```
Mac                                 Android TV
───                                 ──────────
radio.py
  │  adb shell am start
  │  -a VIEW -d 'freedaradio://play?url=…&station=…&label=…'
  ├──────────────────────────────▶  MainActivity (transparent, singleTask)
  │                                    │ Linking.getInitialURL()
  │                                    ▼
  │                                 RadioWidget → TrackPlayer → station stream
```

The public stream is played **directly** by default. `--relay` instead pipes the
station through a local `ffmpeg` MP3 server on the LAN (useful if the TV can't
reach the source itself). The relay serves a single client and stops on
disconnect, so direct mode is the default.

## Layout

| File | Purpose |
| --- | --- |
| `radio.py` | Sends a station to the TV (adb deep link). |
| `radio_local.py` | Older helper: plays a station on *this Mac* with `ffplay`. |
| `App.tsx` | Receives the deep link (React Native `Linking`) and mounts the widget. |
| `src/RadioWidget.tsx` | The mini-player UI + playback. |
| `src/playbackService.ts` | TV remote / notification transport controls. |
| `index.js` | Entry point; registers the playback service. |
| `withTransparentActivity.js` | Expo config plugin: transparent, single-task activity + `freedaradio://` filter. |
| `app.json` | Package name, permissions, plugins. |

## Build & install (run these yourself)

```bash
cd freeda-tv

# 1. Generate native Android code (the app.json plugin does the manifest edits)
npx expo prebuild -p android --clean

# 2. 32-bit ARM for most TVs: edit android/gradle.properties
#    reactNativeArchitectures=armeabi-v7a

# 3. Build the debug APK
cd android && ./gradlew assembleDebug && cd ..

# 4. Install to the TV
adb -s 192.168.1.5:5555 install -r android/app/build/outputs/apk/debug/app-debug.apk
```

## Play a station

```bash
python radio.py kiss                 # Kiss 100 (direct)
python radio.py nrg                  # NRG Radio (direct)
python radio.py kiss --relay         # relay through this Mac (ffmpeg)
python radio.py --tv 192.168.1.5:5555 kiss
```

Config via env vars: `FREEDA_TV_ADDRESS`, `FREEDA_RELAY_PORT`, `FREEDA_RELAY_IP`.

## Troubleshooting

- **"app is not installed"** — the package name is `com.fredomollo.radiowidget`
  (`app.json` → `android.package`). Rebuild/reinstall if it changed.
- **Nothing appears** — confirm the TV accepted `adb connect` and that the deep
  link resolves: `adb -s <tv> shell am start -a android.intent.action.VIEW -d 'freedaradio://play?url=https%3A%2F%2Fexample.com%2Fa.mp3' -p com.fredomollo.radiowidget`.
- **Plays then stops / won't start in `--relay`** — ffmpeg's listener serves one
  client and exits on disconnect; use direct mode, or re-run `radio.py`.
- **Silent failure** — playback errors are shown in the widget subtitle and
  logged with a `[RadioWidget]` prefix in `adb logcat`.
