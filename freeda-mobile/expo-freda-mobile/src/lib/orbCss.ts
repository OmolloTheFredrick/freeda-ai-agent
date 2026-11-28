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
`;