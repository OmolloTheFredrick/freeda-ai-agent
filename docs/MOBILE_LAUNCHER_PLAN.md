# Mobile launcher (home screen): implementation plan

- Status: **in progress** — ML1–ML3 implemented 2026-12-05 (commit `f354e1e`); ML4 open. Phase status lives in `docs/IMPLEMENTATION_PLAN.md`.
- Date / revision: 2026-12-05, r1
- Owner: Fred
- Basis: the owner's `freeda_ai_assistant_mobile_ui.html` (committed as the
  design source) and the request to make it the mobile launcher: fan-out apps
  around the existing orb face, the HTML's rotating rings, and the four apps
  Chat/Radio/Video/Movie. Checked against the mobile app at commit `2c8b7b3`.
- Companion documents: root `AGENTS.md`, `docs/AGENTS.md`,
  `freeda-mobile/expo-freda-mobile/AGENTS.md` (Expo rules), `docs/decisions/`
  (next free number: **0149**), `docs/CHANGELOG.md`,
  `docs/IMPLEMENTATION_PLAN.md`, `docs/VISION_TOOL_PLAN.md` (reuses the camera
  idea later).
- Authority: none over other documents. Where this plan and the code disagree,
  the code wins; record the finding in `docs/decisions/` and mark the deviation
  here.

## 0. How to use this plan (for the coding agent)

1. Read root `AGENTS.md` and `freeda-mobile/expo-freda-mobile/AGENTS.md` first.
   The Expo rules win for anything touching the app.
2. Do the phases in order. Each phase is one commit; run `npx tsc --noEmit` and
   `npx expo lint` before calling it done.
3. Line numbers below are hints from `2c8b7b3`; re-grep before relying on one.
4. Stop and ask the owner at each **Owner decision** marker not answered in §8.
5. The design keeps a **portrait image** as the face; the owner wants the
   mobile's **own orb** instead (drop the portrait). The assistant is **Freeda**.

## 1. Goal

Replace the current mobile launch screen with the design in
`freeda_ai_assistant_mobile_ui.html`: a full-screen home with the Freeda orb at
centre, the design's rotating HUD rings/orbits around it, and a fan-out of app
tokens — **Chat, Radio, Video, Movie** — that reflect the live turn state and
open the phone's own screens.

### Non-goals

- No new backend or gateway work: this is the mobile UI only.
- Do not ship the HTML's portrait image or its "modes" menu (Chat/Plan/Work/Code);
  the tokens are apps, not Freeda modes.
- Do not break the existing chat screen: Chat opens exactly the current chat.
- Not the vision/camera feature; that stays `docs/VISION_TOOL_PLAN.md`.

## 2. What already exists (verified at `2c8b7b3`)

| Need | What is there | Evidence |
| --- | --- | --- |
| Current launcher | `LaunchScreen.tsx` — a "Freeda" hero, New session / Continue, Recent chats/Projects lists, and Music/Video links. Shown while `!launched`. | `src/components/LaunchScreen.tsx` (180 lines); `src/app/index.tsx:2176-2186` |
| Launch/chat toggle | `const [launched, setLaunched] = useState(false)`; `enterChat` sets it true; `goHome` sets it false | `src/app/index.tsx:1273`, `:1699`, `:1704` |
| The orb face | `OrbView` — a WebView rendering the desktop orb page (`ORB_PAGE` + `ORB_OVERRIDE_CSS`), full-screen, with `pose` `'launch'` (lifted, scaled) or a chat-header box | `src/components/OrbView.tsx:69-73`, `:83`, `:92`; `src/lib/orbPage.ts`; `src/lib/orbCss.ts` |
| Orb state | `onChangeState` posts `idle/thinking/speaking/listening`; `updateOrbState` stores it and injects `window.remoteState(state)` into the page | `OrbView.tsx:197`; `src/app/index.tsx:1399-1405` |
| Orb pose by screen | `orbPose = !launched ? 'launch' : avatarBox ?? undefined` | `src/app/index.tsx:1311-1312` |
| Media players | `MediaPanel` with tabs `music`, `radio`, `video`, `movie`; opened by `setMediaTab(...)` + `setMediaOpen(true)`; `initialTab` prop | `src/components/MediaPanel.tsx:11-14`, `:22`; `src/app/index.tsx:1274-1275`, `:2183-2184`, `:2601` |
| Player overlay | `MediaPlayer` (now playing bar) | `src/app/index.tsx:2590` |
| Routing | Expo Router; `_layout.tsx` renders `AppTabs` (NativeTabs: `index`=Home, `explore`) | `src/app/_layout.tsx`; `src/components/app-tabs.tsx` |
| Deps | `react-native-reanimated` 4.7.1, `react-native-webview` 14.0.1, `expo-video`, `expo-audio`. **No `react-native-svg`.** | `freeda-mobile/expo-freda-mobile/package.json:8-40` |
| The design | HUD SVG rings (`hud-spin-cw`/`hud-spin-ccw`), a dashed radial track (`#mode-track`/`#mode-path`), radial tokens (`#mode-options`), a portrait face | `freeda_ai_assistant_mobile_ui.html:433-438`, `:486`, `:495`, `:530-536` |

## 3. Architecture

Keep the current split: the orb face is a WebView behind, the launcher chrome is
React Native in front. The new launcher replaces `LaunchScreen`.

```
src/app/index.tsx
  <OrbView pose={orbPose} onChangeState=... />        (full screen, behind)
  {!launched && <LauncherHome ... />}                 (new, replaces LaunchScreen)
  {launched  && <chat overlay />}                     (unchanged)

LauncherHome (new, RN)
  ├─ status row (Freeda, connection dot/text)
  ├─ fan-out app tokens: Chat · Radio · Video · Movie · Music   (arcs, animated)
  └─ centre hole → the OrbView face shows through

Orb page (inside OrbView's WebView)
  └─ + the design's HUD rings/orbits (SVG + CSS), centred on the face,
     state-driven via window.remoteState(state)
```

Two ways to draw the rings; **Owner decision ML1**:

- **(a) Inject into the orb page (recommended).** Add the design's `<svg>` HUD
  and its `hud-spin-cw`/`hud-spin-ccw` CSS to `MOBILE_ORB_PAGE`
  (`OrbView.tsx:69-73`) via `ORB_OVERRIDE_CSS`/injected markup. The face and
  rings share one canvas and centre; the CSS animations are copied verbatim; no
  new dependency; the existing `remoteState(state)` hook drives a state class.
- **(b) Draw in RN.** Add `react-native-svg` (`npx expo install react-native-svg`)
  and port the SVG + reanimated spin. More code, a new native dep, and the rings
  must be re-centred against the WebView face.

Tokens and press handling stay in RN either way (the app already overlays RN on
the orb).

**State of the turn.** `updateOrbState` already receives the four orb states and
pushes them into the page. The rings take a state class (accent colour / spin
rate), and `LauncherHome` can show the same status text the chat pill uses
(`turnActivity`, `src/app/index.tsx:535-593`).

## 4. Where the design does not match the app

Corrections the coding agent must follow. Record each in the ML0 decision
(**0149**).

1. **Face.** The design's `.freeda-portrait-wrap` image is not the mobile orb.
   Drop it; the center is the existing `OrbView`.
2. **Tokens are apps, not modes.** Replace `#mode-options` (Chat/Plan/Work/Code)
   with **Chat, Radio, Video, Movie**.
3. **Radius/scale.** The design is a 400x400 SVG in a 285px orb. Match the
   existing `'launch'` pose (`translateY(-18vh) scale(0.79)`, `OrbView.tsx:92`)
   or adjust both together, so the face and rings stay concentric.
4. **Routing.** No new route is needed: keep the `launched` toggle. Chat =
   `enterChat`; the media apps = `setMediaTab(...) + setMediaOpen(true)`.
   (`goHome` already returns to the launcher.)
5. **Music.** **Owner decision ML2 (answered 2026-12-05):** add a fifth token,
   **Music**; it opens the `music` tab of `MediaPanel`. The design's portrait and
   "modes" menu are still dropped — the centre is the mobile orb face.
6. **Session picker.** The old launcher is the only place for "New session /
   Continue / Recent"; the chat's `SessionDrawer` covers it. **Owner decision
   ML3** — confirmed that Chat → the chat's drawer is enough.

## 5. Files

- New: `src/components/LauncherHome.tsx` (the ported shell + tokens).
- New (if ML1=(b)): `src/components/HudRings.tsx`.
- Changed: `src/app/index.tsx` (render `LauncherHome` instead of `LaunchScreen`;
  wire the tokens), `src/components/OrbView.tsx` and/or `src/lib/orbCss.ts`
  (rings, ML1=(a)).
- Retired after acceptance: `src/components/LaunchScreen.tsx` (keep until
  accepted, then delete or leave as reference — **Owner decision ML4**).
- Design reference: `freeda_ai_assistant_mobile_ui.html` (already committed).

## 6. Phases

Track IDs `ML0`–`ML4` are **proposed** (owner decision ML5); `docs/AGENTS.md` §2
says not to invent ID schemes, so they need approval like `CA*`/`VIS*`.

### ML0 — Pre-checks and decisions (read-only)

- Settle: rings in the orb page vs RN (ML1); Music token (ML2); session picker
  (ML3); whether the tokens animate open on tap (design does) or are always
  shown; the exact centre/scale so face and rings align.
- Write decision **0149** and a `docs/TOOLS.md`-style note is not needed (no
  tool). No code.

### ML1 — The launcher shell (static)

- Build `LauncherHome.tsx`: status row, five app tokens on arcs (Chat, Radio,
  Video, Movie, Music), center hole.
  Render it instead of `LaunchScreen` while `!launched`. Tokens are inert.
- Verify: `npx tsc --noEmit`, `npx expo lint`; the app opens on the new shell;
  the chat still works.

### ML2 — The rings

- Add the design's HUD SVG + CSS (ML1=(a)) centred on the face, state-driven
  from `remoteState`. Keep the existing `'launch'` pose concentric.
- Verify: rings spin; a live turn changes their state; the face is not obscured.

### ML3 — Wire the apps

- Chat → `enterChat(null)`; Radio/Video/Movie/Music → `setMediaTab(kind)` +
  `setMediaOpen(true)`. Confirm each opens the phone's own player.
- Verify: each token opens the right screen; `goHome` returns to the launcher.

### ML4 — Polish and retire the old launcher

- Fan-out animation, haptics (optional), safe-area, rotation.
- Retire `LaunchScreen.tsx` per ML4 decision.
- Do one live pass on the phone, announced in the turn, then report.

Each phase ends with a `CHANGELOG.md` entry, decision records for choices, and
the app typechecked/linted.

## 7. Risks

- **Concentric alignment** between the RN tokens and the WebView-drawn rings is
  the fiddly part; measure from the same centre and test on a phone, not the
  simulator.
- **WebView + RN layering**: the orb is z0 and the chrome is above
  (`OrbView.tsx:205-213`); keep the tokens pressable and the face visible.
- **Reanimated/SVG**: (b) adds a native dep and an Expo rebuild; (a) avoids it.

## 8. Owner decisions (answer before the phase that needs them)

| ID | Question | Proposed default |
| --- | --- | --- |
| ML1 | Rings drawn in the orb page (a) or in RN with `react-native-svg` (b)? | **(a) orb page — answered 2026-12-05** |
| ML2 | Add a Music token, or keep Music inside the media panel? | **Add a fifth Music token — answered 2026-12-05** |
| ML3 | Is the chat's session drawer enough (drop the old launcher's Recent/New/Continue)? | **Yes — confirmed 2026-12-05** |
| ML4 | Delete `LaunchScreen.tsx` after acceptance, or keep it? | Keep the file, unwired (default) |
| ML5 | Approve the track IDs `ML0`–`ML4`? | **Pending — waiting on owner** |

## 9. Acceptance

The owner can:
1. Open the app and land on the new launcher (orb centred, rings turning).
2. See the face and rings react to a live turn's state.
3. Tap Chat and get the current chat; tap Radio/Video/Movie/Music and get that
   media player on the phone.
4. Return home from chat.
