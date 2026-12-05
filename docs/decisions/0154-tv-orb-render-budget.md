# 0154: TV orb render budget

- Date: 2026-12-05
- Status: accepted
- Source: Android TV launcher responsiveness report

## Question
How should the TV launcher keep the face and orbit animated without starving
remote-driven native controls on low-power TV hardware?

## Finding
The TV launcher embeds the canvas orb from `orb_widget.py` through
`freeda-tv/scripts/build-orb-page.mjs`. Its page requests animation frames
continuously. The prior on-device notes in `freeda-tv/LAUNCHER.md` report about
17 fps with all layers enabled on the tested TV (`freeda-tv/LAUNCHER.md:109–120`).
The builder sets the TV flag (`freeda-tv/scripts/build-orb-page.mjs:71–75`),
which selects the resolution, particle, orbit and frame-rate limits in
`orb_widget.py:452–456`, `:587`, `:624–628`, `:851–882`, and `:1582–1589`. The orb's
TV profile had not been separated from the phone profile.

## Consequence
Generate the TV page with `window.__freedaTV` and apply a TV-only render budget:
0.8 backing DPR, fewer sphere particles/network dots/orbit segments, fewer
visible network links, and a 24 fps canvas cap. The shared phone and desktop
defaults remain unchanged. Physical-TV response and visual smoothness still
need confirmation after installing the generated release build.

- Confirmed on device (2026-12-05): after `npm run build:orb`, `assembleRelease`
  and `freeda tv install`, the owner reports the launcher, orb and remote input
  are noticeably faster. The button/D-pad delay was canvas contention, not a
  separate native problem.
