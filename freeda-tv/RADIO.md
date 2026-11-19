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
  │                                 RadioWidget → expo-audio → station stream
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
| `src/RadioWidget.tsx` | The mini-player UI + playback (via `expo-audio`). |
| `index.js` | Entry point (`registerRootComponent`). |
| `withTransparentActivity.js` | Expo config plugin: transparent, single-task activity + `freedaradio://`, `freedamusic://`, `freedavideo://` and `freedamovie://` filters. |
| `app.json` | Package name, permissions, plugins. |

Playback uses [`expo-audio`](https://docs.expo.dev/versions/v57.0.0/sdk/audio/) —
Expo's official module that supports React Native's New Architecture (which is
mandatory as of RN 0.82). The widget keeps the stream alive in the background by
configuring the audio session with `shouldPlayInBackground` and registering the
Android media session via `player.setActiveForLockScreen(...)`; the
`enableBackgroundPlayback` config-plugin option adds the `AudioControlsService`
foreground service and its permissions.

## Build & install

```bash
cd freeda-tv

# 1. Generate native Android code. The app.json plugins apply the manifest,
#    theme and gradle.properties edits (including reactNativeArchitectures).
npx expo prebuild -p android --clean

# 2. Build the *release* APK. A debug APK skips JS bundling and needs a Metro
#    dev server at runtime, which is not what you want for a TV widget.
cd android && ./gradlew assembleRelease && cd ..

# 3. Install to the TV
adb -s 192.168.1.5:5555 install -r android/app/build/outputs/apk/release/app-release.apk
```

### Toolchain requirements

`assembleRelease` needs a JDK 17+ and the Android SDK:

```
platforms;android-36  build-tools;36.0.0  ndk;27.1.12297006  cmake;3.22.1
```

The NDK is required because `expo-modules-core` compiles C++ via CMake. Point
Gradle at the SDK with `ANDROID_HOME` (or `android/local.properties` →
`sdk.dir=...`).

### Dependencies

```bash
npm install          # .npmrc sets legacy-peer-deps (needed by the RN TV fork)
```

`.npmrc` sets `legacy-peer-deps=true` because `react-native` is aliased to
`react-native-tvos`, whose package metadata bumps npm's resolution of the
upstream `react-native` and trips `ERESOLVE`.

Audio playback goes through `expo-audio` (see above) rather than a third-party
player. `react-native-track-player@4.1.2` was tried and dropped: it cannot work
on RN 0.86's mandatory New Architecture because (a) its Kotlin `@ReactMethod`s
use expression bodies, so the TurboModule parser rejects the module
(`TurboModule system assumes returnType == void iff the method is synchronous`),
and (b) its `MusicService` reaches into `ReactNativeHost`, which the New
Architecture forbids (`You should not use ReactNativeHost directly in the New
Architecture`). Neither the New Architecture nor the module can be patched
around in a way that survives a reinstall.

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
- **A station returns `403 Forbidden` but plays fine in a desktop player** — some
  CDNs (the StreamGuys "AIS Streaming Server" behind Kiss 100, for example) block
  media3's default `User-Agent: okhttp/4.x`. The widget sends its own
  `User-Agent` (`USER_AGENT` in `src/RadioWidget.tsx`) via the source's `headers`,
  which overrides OkHttp's default. To confirm a station is affected, compare
  `curl -o /dev/null -w '%{http_code}' <url>` (fine) with
  `curl -o /dev/null -w '%{http_code}' -A okhttp/4.12.0 <url>` (`403`).
- **Silent failure** — playback errors are shown in the widget subtitle and
  logged with a `[RadioWidget]` prefix in `adb logcat`.
