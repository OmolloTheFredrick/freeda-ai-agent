# 0106: The phone's orb draws no controls and does not zoom

- Date: 2026-11-28
- Status: accepted
- Source: owner request from the phone — remove the orb's control buttons and
  stop pinch-to-zoom on mobile

## Question

Why does the phone's background orb still show control buttons, and why can it
be pinched/zoomed when it is meant to be a fixed background?

## Finding

- `assets/orb/orbPage.json` (the bundled orb page) draws a control bar `#top`
  holding four `button.mode` dots (idle/listening/thinking/speaking), five
  `button.lyr` layer toggles (rings/dots/orb/face/orbit) and a `#close` button.
  `ORB_OVERRIDE_CSS` (`src/lib/orbCss.ts`) hid `#bar`, `#modes`, `#chips` and
  `#route` but never `#top`, so those controls stayed visible over the face.
- The page's viewport meta is `width=device-width, initial-scale=1,
  viewport-fit=cover` — no `maximum-scale` or `user-scalable` — and `OrbView`
  passed no scroll/zoom props to `react-native-webview` (14.0.1), so a pinch or
  double-tap scaled the page and could leave the face shifted or enlarged.

## Consequence

- `ORB_OVERRIDE_CSS` hides `#top` and makes the page a non-gesture surface:
  `touch-action: none`, `user-select: none`, `-webkit-touch-callout: none` and
  `-webkit-text-size-adjust: 100%` on `html`, `body`, `#wrap`, `#stage`, `#c`
  and `canvas`.
- `OrbView` pins the viewport (`maximum-scale=1, minimum-scale=1,
  user-scalable=no, viewport-fit=cover`) at document-start and re-asserts it in
  `onLoadEnd` (the page's own meta is parsed after the injected script). It also
  swallows `gesturestart`/`gesturechange`/`gestureend`, multi-touch `touchmove`
  and `dblclick`, and sets `scrollEnabled={false}`, `bounces={false}`,
  `scalesPageToFit={false}`, `setBuiltInZoomControls={false}` and
  `setDisplayZoomControls={false}` on the WebView.
- Mobile only; no flag. The desktop orb page keeps its controls.
- Verification: `npx tsc --noEmit` exit 0 and `npx expo lint` exit 0
  (2026-11-28). A live device pass is **UNKNOWN** (not run); the orb is a
  WebView, so it picks the change up on the next app/WebView load rather than a
  fast-refresh of the native screen.