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

const MOBILE_ORB_PAGE = ORB_PAGE.replace(
  '<head>',
  `<head><style id="freeda-mobile-orb-ui">${ORB_OVERRIDE_CSS}</style>`
  + `<style>html { background: #0f172a; }</style><script>${BOOT_SCRIPT}</script>`,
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
