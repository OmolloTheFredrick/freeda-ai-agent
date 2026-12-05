export const ORB_OVERRIDE_CSS = `
  /* Hide all the existing HTML UI */
  #wrap > #bar { display: none !important; }
  #wrap > #modes { display: none !important; }
  #wrap > #chips { display: none !important; }
  #wrap > #route { display: none !important; }
  /* The orb's own control bar: mode dots, layer toggles and the close button.
     It is desktop chrome -- the phone drives these from Freeda, so it must not
     draw a second set of controls over the face. */
  #top { display: none !important; }
  /* Make the stage take up the full screen */
  #wrap { padding: 0 !important; }
  /* The orb is a fixed background. A pan, pinch or double-tap zoom would slide
     the face off-screen and leave it stuck, so the page takes no gestures. */
  html, body, #wrap, #stage, #c, canvas {
    touch-action: none !important;
    -webkit-user-select: none !important;
    user-select: none !important;
    -webkit-touch-callout: none !important;
    -webkit-text-size-adjust: 100% !important;
  }
  /* --- Mobile launcher HUD: the design's rotating rings around the face ---
     Injected into #stage (see OrbView) so it shares the face's canvas and the
     'launch' pose transform, keeping the rings concentric with the orb. */
  #freeda-hud {
    position: absolute; left: 50%; top: 50%;
    width: min(78vw, 320px); aspect-ratio: 1 / 1;
    transform: translate(-50%, -50%);
    z-index: 1; pointer-events: none;
  }
  #freeda-hud svg { width: 100%; height: 100%; overflow: visible; display: block; }
  #freeda-hud .freeda-spin-cw { transform-origin: 200px 200px; animation: freeda-spin-cw 26s linear infinite; }
  #freeda-hud .freeda-spin-ccw { transform-origin: 200px 200px; animation: freeda-spin-ccw 34s linear infinite; }
  #freeda-hud .freeda-hud-pulse { animation: freeda-hud-pulse 3.2s ease-in-out infinite; }
  @keyframes freeda-spin-cw { to { transform: rotate(360deg); } }
  @keyframes freeda-spin-ccw { to { transform: rotate(-360deg); } }
  @keyframes freeda-hud-pulse { 0%, 100% { opacity: 0.45; } 50% { opacity: 0.95; } }
  /* The rings take the live turn's pace: idle drifts, thinking/working spin up. */
  #freeda-hud[data-state="idle"] .freeda-hud-pulse { animation: none; opacity: 0.4; }
  #freeda-hud[data-state="thinking"] .freeda-spin-cw { animation-duration: 12s; }
  #freeda-hud[data-state="thinking"] .freeda-spin-ccw { animation-duration: 16s; }
  #freeda-hud[data-state="speaking"] .freeda-spin-ccw { animation-duration: 14s; }
  #freeda-hud[data-state="listening"] .freeda-hud-pulse { animation-duration: 1.6s; }
`;