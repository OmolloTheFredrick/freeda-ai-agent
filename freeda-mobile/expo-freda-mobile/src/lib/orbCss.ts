export const ORB_OVERRIDE_CSS = `
  /* Hide all the existing HTML UI */
  #wrap > #bar { display: none !important; }
  #wrap > #modes { display: none !important; }
  #wrap > #chips { display: none !important; }
  #wrap > #route { display: none !important; }
  /* Make the stage take up the full screen */
  #wrap { padding: 0 !important; }
  /* Launch screen: lift and shrink the face above the session panel. */
  #stage { transition: transform 0.6s cubic-bezier(0.2, 0.8, 0.2, 1); }
  html.launch #stage { transform: translateY(-21vh) scale(0.72); }
`;