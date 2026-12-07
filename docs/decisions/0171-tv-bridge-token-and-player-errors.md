# 0171: The TV player reads the bridge token, and reports real player errors

- Date: 2026-11-27
- Status: accepted
- Source: TV player bug sweep (music/video library, queue, playback)

## Question

Why does the TV sit on "loading video" and fail every search, when the phone and
desktop reach the same bridge?

## Finding

`freeda-tv/src/mediaGateway.ts` hard-coded the URL and the old dev literal:

```
const BRIDGE_URL = 'ws://192.168.1.3:18789';
const BRIDGE_TOKEN = 'freeda-dev-token-12345';
```

That literal is gone. `freeda_core/bridge_token.py` resolves
`FREEDA_MOBILE_TOKEN` (here a 43-character value from `.env`) and the bridge
refuses to start without one; a failed handshake is rate limited per address
(`AUTH_LIMITER`, 5 failures in 60s blocks the IP for 300s, and blocked sockets
are closed with no reply). An old TV build therefore connected, failed the
handshake, and got "Connection to Freeda closed": searches returned nothing and
players sat on the loading line. The phone already reads its values from
`EXPO_PUBLIC_GATEWAY_*` (`freeda-mobile/.../src/lib/config.ts`).

Two supporting facts found while testing:

- The overlay printed `Playback error` for every failure, hiding a CDN `403`
  behind an unknown cause. `expo-video` exposes the reason on the `statusChange`
  event (`StatusChangeEventPayload.error`), so it can be shown.
- `uiautomator dump` fails with "could not get idle state" while a video is
  playing, so an old dump is returned. Video rendering must be judged from
  `dumpsys SurfaceFlinger --latency` (advancing frame timestamps) and
  `dumpsys media_session` (state=3 with an advancing position), not the UI dump.

## Consequence

Read the bridge URL and token from the build environment, like the phone, and
fail with a clear message when no token was baked in. Append the player's own
error message to the overlay line. Document the build command in
`freeda-tv/README.md`. Verified on the TV: search returns rows, a searched video
plays (advancing frames and position), add-to-queue moves the shared store 1 to 2,
and Music opens with Search/Queue/Playlists.

Branch `fix/tv-bridge-token-and-player-error` (off `main`). Numbers 0061 to 0066
were taken by other in-flight branches, so this record was written as 0067; it is
renumbered 0171 on merge because 0067 is owned by the code-session rotation
record.
