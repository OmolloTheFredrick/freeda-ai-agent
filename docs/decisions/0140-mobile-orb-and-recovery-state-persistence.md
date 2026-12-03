# 0140: Keep mobile orb and recovery state persistent

- Date: 2026-12-02
- Status: implemented; Android device verification pending
- Source: owner report that Android had no orb and mobile recovery options
  reverted on both platforms after a brief delay

## Question

Why did the Android orb disappear, and why did **Check Previous Work** appear
to work briefly before its actions became disabled again?

## Finding

- Mobile restored visible orb layers from per-device saved desktop preferences.
  With all visible layers off, the phone-specific hidden-globe rule left no art.
- A late duplicate `finish` journal record could follow `recovery_status` and
  overwrite the newer status check during the next live/history refresh.

## Consequence

- Mobile forces the face, ring, particles, and orbit layers on after loading
  preferences; it continues to hide the separate inner-globe layer as intended.
- Journal folding applies the latest recovery-status event after terminal
  finish records, and live refresh preserves a confirmed stop for the same
  failed turn. Actions that start work still validate the current turn and busy
  state.
- Regression tests cover both cases: **30 focused tests passed** and TypeScript
  compilation passed. Live Android rendering still needs device verification.
