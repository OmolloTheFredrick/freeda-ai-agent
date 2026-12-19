#!/usr/bin/env node
/**
 * Generates `src/launcher/orb/orbPage.generated.ts` — the orb-only page.
 *
 * The launcher draws its own chrome with React Native components. The one thing
 * React Native cannot draw is Freeda herself, so this page is Freeda's real orb
 * and nothing else: the page is copied verbatim out of `assets/orb_widget.html` (five
 * canvas layers: ring, dots, orb, face, orbit) and the only edits are
 *
 *   - inline `freeda-face.png` / `freeda-rings.png` as data URIs — the same
 *     trick `orb_widget.py::_embed_asset` uses, because `file://` is blocked
 *     from html strings;
 *   - force `window.__freedaMobile`, which hides the glass globe and the
 *     desktop-only layer bar (on TV we want face + particles + rings);
 *   - hide the desktop chrome (input bar, mode buttons, layer bar, close), so
 *     nothing but the canvas remains;
 *   - make the page transparent and remove the padding, so the WebView is a
 *     see-through hole in the React Native layout.
 *
 * The WebView is sized by React Native to the same box the old HTML stage used
 * (40vw x 58vh), so `R = min(W / 3.7, H * 0.29)` resolves identically and the
 * orb is pixel-for-pixel the same size as before.
 *
 * Run with: npm run build:orb
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// `new URL(...).pathname` percent-encodes spaces (this repo lives under
// "Agentic Work"), so decode through fileURLToPath.
const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const appDir = path.resolve(scriptDir, '..');
const repoRoot = path.resolve(appDir, '..');

const ASSETS_DIR = path.join(repoRoot, 'app', 'freeda_app', 'assets');
const ORB_SOURCE = path.join(ASSETS_DIR, 'orb_widget.html');
const ASSETS = ['freeda-face.png', 'freeda-rings.png'];
const OUT = path.join(appDir, 'src', 'launcher', 'orb', 'orbPage.generated.ts');

// Only what is needed to turn the desktop widget into a transparent orb view.
// Anything layout-related lives in React Native.
const CSS = `
/* Transparent so the native backdrop shows through. */
html, body { background: transparent !important; }
/* The wrapper ships with 14px of padding for the desktop input bar. */
#wrap { padding: 0 !important; }
/* Desktop-only chrome. Kept in the DOM: the orb script binds to some of it. */
#top, #bar, #modes, #chips, #route, #close { display: none !important; }
* { -webkit-tap-highlight-color: transparent; }
`;

// ---------------------------------------------------------------------------
// Extract ORB_PAGE and strip it down to the orb.
// ---------------------------------------------------------------------------
// Since 2026-12-20 the page is a first-class asset (extracted out of
// orb_widget.py, which now reads it back at import); no more regex surgery.
if (!fs.existsSync(ORB_SOURCE)) {
  throw new Error('Could not find ' + ORB_SOURCE);
}
let html = fs.readFileSync(ORB_SOURCE, 'utf8');

const replaceOnce = (needle, replacement, label) => {
  if (!html.includes(needle)) {
    throw new Error(`Anchor not found (${label}): ${needle.slice(0, 60)}`);
  }
  html = html.replace(needle, replacement);
};

// The TV orb always behaves like the phone page: no glass globe, no desktop
// chrome. `?mobile` is how the phone app asks for this at runtime.
replaceOnce(
  "<script>if (location.search.indexOf('mobile') !== -1) window.__freedaMobile = true;</script>",
  '<script>window.__freedaMobile = true; window.__freedaTV = true;</script>',
  'mobile flag'
);
replaceOnce('</style></head>', `${CSS}</style></head>`, 'style');

// Inline the art exactly like orb_widget._embed_asset does.
for (const file of ASSETS) {
  let abs = path.join(ASSETS_DIR, file);
  if (!fs.existsSync(abs)) abs = path.join(repoRoot, file);
  const b64 = fs.readFileSync(abs).toString('base64');
  const before = html.length;
  html = html.split(file).join(`data:image/png;base64,${b64}`);
  console.log(`${file}: ${before} -> ${html.length} bytes`);
}

fs.mkdirSync(path.dirname(OUT), { recursive: true });
fs.writeFileSync(
  OUT,
  `// GENERATED FILE — do not edit.\n` +
    `// Source: assets/orb_widget.html + freeda-face.png + freeda-rings.png\n` +
    `// Regenerate with: npm run build:orb\n` +
    `export const ORB_HTML: string = ${JSON.stringify(html)};\n` +
    `// The face artwork, reused by the small decorative orb on the apps screen.\n` +
    `// Extracted from ORB_HTML so the ~700 KB image is not shipped twice.\n` +
    `export const ORB_FACE_URI: string = (ORB_HTML.match(/data:image\\/png;base64,[A-Za-z0-9+/=]+/) || [''])[0];\n`
);

console.log(`wrote ${OUT} (${fs.statSync(OUT).size} bytes)`);
