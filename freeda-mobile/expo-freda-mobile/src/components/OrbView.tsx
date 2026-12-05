import { useEffect, useRef, useState } from 'react';
import { AppState, View, StyleSheet } from 'react-native';
import { WebView } from 'react-native-webview';
import { ORB_PAGE } from '../lib/orbPage';
import { ORB_OVERRIDE_CSS } from '../lib/orbCss';
import { phoneLog } from '../lib/gateway';

// Runs before the orb page's own script. Android's WebView does not reliably run
// injectedJavaScriptBeforeContentLoaded, so this lives in the document itself.
const BOOT_SCRIPT = `
(function(){
  window.__freedaMobile = true;
  var post = function (o) { try { window.ReactNativeWebView.postMessage(JSON.stringify(o)); } catch (e) {} };
  var log = function (m) { post({ kind: 'log', msg: m }); };
  window.__orbLog = log;

  window.addEventListener('error', function (e) {
    log('error: ' + (e.message || (e.target && e.target.tagName) || 'unknown') + ' @' + (e.lineno || 0));
  }, true);
  window.addEventListener('unhandledrejection', function (e) {
    log('rejection: ' + (e.reason && (e.reason.message || e.reason)));
  });
  // A lost GPU context leaves the canvas blank; ask the app to rebuild the orb.
  window.addEventListener('webglcontextlost', function () { post({ kind: 'lost' }); }, true);

  // The orb is a fixed background: pinch, pan and double-tap zoom would slide the
  // face off-screen and leave it there.
  var stop = function (e) { if (e.cancelable) e.preventDefault(); };
  ['gesturestart', 'gesturechange', 'gestureend', 'dblclick'].forEach(function (n) {
    document.addEventListener(n, stop, { passive: false });
  });
  document.addEventListener('touchmove', function (e) {
    if (e.touches && e.touches.length > 1) stop(e);
  }, { passive: false });

  // The page is written for the desktop pywebview bridge; give it a quiet stand-in.
  window.pywebview = { api: {
    ask: function () { return Promise.resolve({ reply: '', error: null }); },
    transcribe_audio: function () { return Promise.resolve(''); },
    get_modes: function () { return Promise.resolve({ brain: false, work: false, route: 'direct', label: '' }); },
    set_modes: function () { return Promise.resolve({}); },
    state_changed: function () {}, relayout: function () {}, close_all: function () {}
  } };
  setTimeout(function () { try { window.dispatchEvent(new Event('pywebviewready')); } catch (e) {} }, 100);

  var frames = 0, raf = window.requestAnimationFrame.bind(window);
  window.requestAnimationFrame = function (cb) { return raf(function (t) { frames++; cb(t); }); };
  setTimeout(function () {
    try {
      var st = document.getElementById('stage'), r = st ? st.getBoundingClientRect() : null;
      var ua = (navigator.userAgent.match(/Chrome\\/[\\d.]+/) || navigator.userAgent.match(/Version\\/[\\d.]+/) || [''])[0];
      log('page ' + innerWidth + 'x' + innerHeight + ' dpr=' + devicePixelRatio + ' ' + ua
        + ' stage=' + (r ? Math.round(r.width) + 'x' + Math.round(r.height) + '@' + Math.round(r.top) : 'none')
        + ' art=' + (typeof W === 'number' ? Math.round(W) + 'x' + Math.round(H) : '?')
        + ' face=' + (typeof faceReady !== 'undefined' ? faceReady : '?')
        + ' frames=' + frames);
    } catch (e) { log('diag failed: ' + e.message); }
  }, 2500);
  // Frame rate once the quality check has settled.
  var base = 0;
  setTimeout(function () { base = frames; }, 6000);
  setTimeout(function () {
    log('fps=' + ((frames - base) / 4).toFixed(0) + ' dpr=' + (typeof DPR === 'number' ? DPR : '?')
      + ' lite=' + (typeof LITE === 'boolean' ? LITE : '?'));
  }, 10000);
})();
`;

const FREEDA_HUD = `
<div id="freeda-hud" data-state="idle" aria-hidden="true">
  <svg viewBox="0 0 400 400" fill="none" xmlns="http://www.w3.org/2000/svg">
    <defs>
      <filter id="freedaCyanGlow" x="-25%" y="-25%" width="150%" height="150%">
        <feGaussianBlur stdDeviation="2.6" result="blur" />
        <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
      </filter>
      <filter id="freedaNodeGlow" x="-60%" y="-60%" width="220%" height="220%">
        <feGaussianBlur stdDeviation="3.5" result="blur" />
        <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
      </filter>
      <linearGradient id="freedaRingGrad" x1="60" y1="60" x2="340" y2="340" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#5da9ff" stop-opacity="0.7" />
        <stop offset="50%" stop-color="#2c68b8" stop-opacity="0.35" />
        <stop offset="100%" stop-color="#4da6ff" stop-opacity="0.65" />
      </linearGradient>
      <linearGradient id="freedaOrbitTail" x1="25" y1="150" x2="120" y2="290" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#9ad0ff" stop-opacity="0.9" />
        <stop offset="55%" stop-color="#4da6ff" stop-opacity="0.35" />
        <stop offset="100%" stop-color="#2c68b8" stop-opacity="0" />
      </linearGradient>
    </defs>
    <g filter="url(#freedaCyanGlow)" class="freeda-hud-pulse">
      <path d="M 244 43.5 A 164 164 0 0 1 261 48.2" stroke="#5b9bf8" stroke-width="4.2" stroke-linecap="round" />
      <path d="M 278 55.2 A 164 164 0 0 1 293 63.4" stroke="#5b9bf8" stroke-width="4.2" stroke-linecap="round" />
      <path d="M 308.5 74.2 A 164 164 0 0 1 321.5 85.8" stroke="#5b9bf8" stroke-width="4.2" stroke-linecap="round" />
    </g>
    <g class="freeda-spin-cw">
      <circle cx="200" cy="200" r="154" stroke="#4da6ff" stroke-opacity="0.48" stroke-width="1.2" stroke-dasharray="3 4" />
      <circle cx="200" cy="200" r="148" stroke="#2c68b8" stroke-opacity="0.55" stroke-width="1" />
      <path d="M 168 49 L 175 55 L 225 55 L 232 49" stroke="#5da9ff" stroke-opacity="0.55" stroke-width="1.1" />
      <path d="M 347 172 L 341 178 L 341 222 L 347 228" stroke="#5da9ff" stroke-opacity="0.5" stroke-width="1.1" />
      <path d="M 53 176 L 59 182 L 59 224 L 53 230" stroke="#5da9ff" stroke-opacity="0.5" stroke-width="1.1" />
    </g>
    <g class="freeda-spin-ccw">
      <circle cx="200" cy="200" r="139" stroke="url(#freedaRingGrad)" stroke-width="1.3" stroke-dasharray="48 16 12 16 84 22" />
      <circle cx="200" cy="200" r="131" stroke="#3b82f6" stroke-opacity="0.34" stroke-width="0.9" stroke-dasharray="2 6" />
      <g opacity="0.55">
        <circle cx="321" cy="176" r="13" stroke="#4da6ff" stroke-width="0.9" />
        <circle cx="321" cy="176" r="9" stroke="#4da6ff" stroke-width="0.8" />
        <circle cx="321" cy="176" r="5" stroke="#7cc0ff" stroke-width="0.8" />
      </g>
      <g opacity="0.52">
        <circle cx="84" cy="242" r="14" stroke="#4da6ff" stroke-width="0.9" />
        <circle cx="84" cy="242" r="9.5" stroke="#4da6ff" stroke-width="0.8" />
        <circle cx="84" cy="242" r="5" stroke="#7cc0ff" stroke-width="0.8" />
      </g>
      <path d="M 332 204 L 342 212 L 342 246 L 328 260" stroke="#4da6ff" stroke-opacity="0.45" stroke-width="1" />
      <circle cx="328" cy="260" r="2" fill="#6cb8ff" fill-opacity="0.7" />
    </g>
    <g>
      <path d="M 33 136 C 24 205, 58 264, 128 286" stroke="url(#freedaOrbitTail)" stroke-width="1.3" stroke-dasharray="2.5 2.5" />
      <path d="M 18 188 C 44 235, 92 256, 148 258" stroke="#5da9ff" stroke-opacity="0.32" stroke-width="1" />
      <circle cx="33" cy="136" r="6.5" fill="#7dc4ff" fill-opacity="0.28" filter="url(#freedaNodeGlow)" />
      <circle cx="33" cy="136" r="2.4" fill="#e6f4ff" filter="url(#freedaNodeGlow)" />
      <circle cx="32" cy="202" r="1.8" fill="#8ccbff" fill-opacity="0.85" />
    </g>
    <g opacity="0.75">
      <ellipse cx="200" cy="316" rx="118" ry="16" stroke="#3c82dc" stroke-opacity="0.45" stroke-width="1" />
      <ellipse cx="200" cy="316" rx="92" ry="12" stroke="#4da6ff" stroke-opacity="0.4" stroke-width="0.9" />
      <ellipse cx="200" cy="316" rx="64" ry="8" stroke="#6cb8ff" stroke-opacity="0.45" stroke-width="0.9" />
    </g>
  </svg>
</div>`;

const MOBILE_ORB_PAGE = ORB_PAGE
  .replace(
    '<head>',
    `<head><style id="freeda-mobile-orb-ui">${ORB_OVERRIDE_CSS}</style>`
    + `<style>html { background: #0f172a; }</style><script>${BOOT_SCRIPT}</script>`,
  )
  // The launcher HUD rings live inside #stage so they inherit the face's pose
  // transform and stay concentric. The pose script hides them off the launcher.
  .replace(
    '<div id="stage" class="pywebview-drag-region">',
    '<div id="stage" class="pywebview-drag-region">' + FREEDA_HUD,
  );

type Props = {
  webRef: React.RefObject<WebView<object> | null>;
  onChangeState: (state: 'idle' | 'thinking' | 'speaking' | 'listening') => void;
  /** Lift the face (launch screen) or shrink it into a box such as the chat header avatar. */
  pose?: OrbPose;
};

/** Where the face sits: lifted on the launch screen, or shrunk into a box (window coords), e.g. the chat header. */
export type OrbPose = 'launch' | { left: number; top: number; width: number; height: number };

const poseScript = (pose: OrbPose | undefined) => `
  (function(){
    var s = document.getElementById('stage');
    if (!s) return;
    var pose = ${JSON.stringify(pose ?? null)};
    var hud = document.getElementById('freeda-hud');
    if (hud) hud.style.display = (pose === 'launch') ? 'block' : 'none';
    s.style.transition = 'transform 0.6s cubic-bezier(0.2, 0.8, 0.2, 1)';
    s.style.transformOrigin = '50% 50%';
    if (pose === 'launch') s.style.transform = 'translateY(-18vh) scale(0.79)';
    else if (pose) {
      // Fit the art (a 1108x960 box, centred at 543,459 within it) to the box, keyed off where
      // the page actually drew it (S/OX/OY/W are the page's canvas mapping). Offsets ignore
      // transforms, so this works from whatever pose the stage is currently in.
      var box = function(e){ var x = 0, y = 0; for (var n = e; n; n = n.offsetParent) { x += n.offsetLeft; y += n.offsetTop; } return { x: x, y: y, w: e.offsetWidth, h: e.offsetHeight }; };
      var sb = box(s), cv = document.getElementById('c'), cb = cv ? box(cv) : sb;
      var sc = typeof S === 'number' ? S : Math.min(cb.w / 1108, cb.h / 960) * 0.98;
      var f = typeof W === 'number' && W > 0 ? cb.w / W : 1;
      var ax = cb.x + (typeof OX === 'number' ? OX + 543 * sc : cb.w / 2 / f) * f;
      var ay = cb.y + (typeof OY === 'number' ? OY + 459 * sc : cb.h / 2 / f) * f;
      var k = Math.min(1, Math.min(pose.width / (1108 * sc * f), pose.height / (960 * sc * f)) * 0.95);
      var ox = sb.x + sb.w / 2, oy = sb.y + sb.h / 2;
      var dx = pose.left + pose.width / 2 - ox - k * (ax - ox);
      var dy = pose.top + pose.height / 2 - oy - k * (ay - oy);
      s.style.transform = 'translate(' + dx + 'px, ' + dy + 'px) scale(' + k + ')';
    } else s.style.transform = 'none';
  })();
  true;
`;

export function OrbView({ webRef, onChangeState, pose }: Props) {
  const poseRef = useRef(pose);
  // iOS reclaims WebGL web views while the app sits in the background (e.g. playing music),
  // leaving a blank page. Bumping the key rebuilds the orb from scratch.
  const [generation, setGeneration] = useState(0);
  const alive = useRef(true);
  const rebuild = () => setGeneration((g) => g + 1);

  const loaded = useRef(false);

  // Ask the page to answer; a silent page is dead and gets rebuilt. Checked on
  // resume and every few seconds, since iOS can kill it while the app is open too.
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const check = () => {
      if (!loaded.current || AppState.currentState !== 'active') return;
      alive.current = false;
      webRef.current?.injectJavaScript(
        "window.__freedaResize && window.__freedaResize();"
        + "window.ReactNativeWebView.postMessage(JSON.stringify({kind:'alive'})); true;");
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (!alive.current && loaded.current) { phoneLog('orb silent, rebuilding'); loaded.current = false; rebuild(); }
      }, 2000);
    };
    const sub = AppState.addEventListener('change', (next) => { if (next === 'active') check(); });
    const every = setInterval(check, 15000);
    const first = setTimeout(check, 3000);
    return () => { sub.remove(); clearInterval(every); clearTimeout(first); clearTimeout(timer); };
  }, [webRef]);

  useEffect(() => {
    poseRef.current = pose;
    webRef.current?.injectJavaScript(poseScript(pose));
  }, [pose, webRef]);

  return (
    <View style={styles.container}>
      <WebView<object>
        key={generation}
        ref={webRef}
        source={{ html: MOBILE_ORB_PAGE, baseUrl: 'https://localhost/?mobile=1' }}
        style={styles.web}
        originWhitelist={['*']}
        javaScriptEnabled
        domStorageEnabled
        allowsInlineMediaPlayback
        mixedContentMode="always"
        // The orb never scrolls. Pin the WebView's own zoom/scroll machinery so
        // a pinch cannot scale the page behind the native UI.
        scrollEnabled={false}
        bounces={false}
        scalesPageToFit={false}
        setBuiltInZoomControls={false}
        setDisplayZoomControls={false}
        onLoadStart={() => phoneLog(`orb load start (gen ${generation})`)}
        onError={(e) => phoneLog(`orb error ${e.nativeEvent.description}`)}
        onLayout={(e) => phoneLog(`orb layout ${Math.round(e.nativeEvent.layout.width)}x${Math.round(e.nativeEvent.layout.height)}`)}
        onLoadEnd={() => {
          phoneLog(`orb load end (gen ${generation})`);
          loaded.current = true;
          webRef.current?.injectJavaScript(`
            window.__freedaResize && window.__freedaResize();
            (function () {
              var v = document.querySelector('meta[name=viewport]');
              if (v) v.setAttribute('content', 'width=device-width, initial-scale=1, maximum-scale=1, minimum-scale=1, user-scalable=no, viewport-fit=cover');
              if (typeof LAYERS !== 'undefined') {
                LAYERS.orb.on = false;
                LAYERS.orb.a = 0;
                if (typeof applyLayers === 'function') applyLayers();
              }
            })();
            true;
          `);
          webRef.current?.injectJavaScript(poseScript(poseRef.current));
        }}
        onContentProcessDidTerminate={() => { phoneLog('orb process terminated'); loaded.current = false; rebuild(); }}
        onRenderProcessGone={() => { loaded.current = false; rebuild(); }}
        onMessage={(e) => {
          try {
            const msg = JSON.parse(e.nativeEvent.data);
            if (msg.kind === 'alive') alive.current = true;
            else if (msg.kind === 'log') phoneLog(`orb ${msg.msg}`);
            else if (msg.kind === 'lost') { phoneLog('orb GL context lost'); loaded.current = false; rebuild(); }
            else if (msg.kind === 'state') onChangeState(msg.state);
          } catch {}
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { 
    ...StyleSheet.absoluteFill, 
    zIndex: 0,
  },
  web: { 
    flex: 1, 
    backgroundColor: 'transparent',
  },
});
