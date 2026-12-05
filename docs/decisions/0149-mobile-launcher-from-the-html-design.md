# 0149: The mobile launcher is the HTML design (orb face + HUD rings + app fan-out)

- Date: 2026-12-05
- Status: confirmed
- Source: owner request — make `freeda_ai_assistant_mobile_ui.html` the mobile
  launcher, keeping the mobile orb face and the design's rotating rings, with
  Chat/Radio/Video/Movie/(Music) apps. Owner approved the `ML0`–`ML4` IDs and
  answered ML1/ML2/ML3 (see `docs/MOBILE_LAUNCHER_PLAN.md` §8).

## Question

How should the design become the phone's default screen without breaking the
existing orb and chat, and where do the rings, the face, and the apps live?

## Finding

- The app already has the seam: `index.tsx` toggles `launched` (false → the
  launch screen, true → the chat) and draws `OrbView` full-screen behind it
  (`src/app/index.tsx:1273`, `:2174`, `:1311`). So the launcher is a drop-in for
  `LaunchScreen`, no routing change.
- The face is the `OrbView` WebView (the desktop orb page + `ORB_OVERRIDE_CSS`);
  it already reports `idle/thinking/speaking/listening` and pushes the state into
  the page (`OrbView.tsx:197`, `index.tsx:1399`). The design's portrait image is
  not that face and is dropped; the design's "modes" menu is replaced by apps.
- The media players already exist as `MediaPanel` tabs `music/radio/video/movie`
  (`MediaPanel.tsx:11-14`), opened with `setMediaTab(kind) + setMediaOpen(true)`.
- `react-native-svg` is not installed; the rings are copied into the orb page so
  no native dependency is added.

## Consequence

- **ML1–ML3 built** (2026-12-05, on `feat/unified-ui-ux-improvements`):
  - `src/components/LauncherHome.tsx` — the shell: a status row and five app
    tokens (Chat/Radio/Video/Movie/Music) fanned on an arc, centre clear for the
    face. Replaces `LaunchScreen` at `!launched` (`index.tsx`).
  - The design's HUD rings injected into `#stage` inside the orb page
    (`OrbView.tsx` `FREEDA_HUD` + `orbCss.ts`), so they inherit the face's pose
    transform and stay concentric; the pose script hides them off the launcher;
    `updateOrbState` sets their `data-state` so they take the turn's pace.
  - Wiring: Chat → `enterChat(null)`; Radio/Video/Movie/Music → `setMediaTab` +
    `setMediaOpen(true)` (`mediaTab` widened to include `radio`).
- **ML4 open**: on-device alignment/scale of the rings to the face, the fan-out
  polish, and retiring `LaunchScreen` (kept unwired) — needs one phone pass.
- Rejected: drawing the rings in RN (adds `react-native-svg` + a native rebuild);
  a new route for the launcher (the `launched` toggle already fits).
- Files: `src/components/LauncherHome.tsx`, `src/components/OrbView.tsx`,
  `src/lib/orbCss.ts`, `src/app/index.tsx`; plan in `docs/MOBILE_LAUNCHER_PLAN.md`.
