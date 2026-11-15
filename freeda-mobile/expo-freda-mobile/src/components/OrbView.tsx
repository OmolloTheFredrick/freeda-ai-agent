import { View, StyleSheet } from 'react-native';
import { WebView } from 'react-native-webview';
import { ORB_PAGE } from '../lib/orbPage';
import { ORB_OVERRIDE_CSS } from '../lib/orbCss';

type Props = {
  webRef: React.RefObject<WebView<object> | null>;
  onChangeState: (state: 'idle' | 'thinking' | 'speaking' | 'listening') => void;
};

export function OrbView({ webRef, onChangeState }: Props) {
  const injected = `
    (function(){
      // Let the orb page know it is running inside the phone app. It uses this
      // to keep the glass globe layer off while preserving the other layers.
      window.__freedaMobile = true;
      // The app opens on the launch screen; the native side drops this class
      // when the user goes into a chat.
      document.documentElement.classList.add('launch');

      // Inject CSS to hide the HTML UI
      var style = document.createElement('style');
      style.innerHTML = ${JSON.stringify(ORB_OVERRIDE_CSS)};
      (document.head || document.documentElement).appendChild(style);

      // Force dark background on the page. At document-start time <body> may
      // not exist yet, so fall back to the root element instead of throwing.
      if (document.body) {
        document.body.style.background = '#0f172a';
      } else {
        document.documentElement.style.background = '#0f172a';
      }

      // Shim pywebview so it doesn't crash
      window.pywebview = {
        api: {
          ask: function() { return Promise.resolve({ reply: '', error: null }); },
          transcribe_audio: function() { return Promise.resolve(""); },
          get_modes: function() { return Promise.resolve({ brain: false, work: false, route: 'direct', label: '' }); },
          set_modes: function() { return Promise.resolve({}); },
          state_changed: function() {},
          relayout: function() {},
          close_all: function() {}
        }
      };
      setTimeout(function(){ try { window.dispatchEvent(new Event('pywebviewready')); } catch(e) {} }, 100);
    })();
    true;
  `;

  return (
    <View style={styles.container}>
      <WebView<object>
        ref={webRef}
        source={{ html: ORB_PAGE, baseUrl: 'https://localhost/?mobile=1' }}
        style={styles.web}
        originWhitelist={['*']}
        javaScriptEnabled
        domStorageEnabled
        allowsInlineMediaPlayback
        mixedContentMode="always"
        injectedJavaScriptBeforeContentLoaded={injected}
        onLoadEnd={() => {
          webRef.current?.injectJavaScript(`
            window.__freedaResize && window.__freedaResize();
            if (typeof LAYERS !== 'undefined') {
              LAYERS.orb.on = false;
              LAYERS.orb.a = 0;
              if (typeof applyLayers === 'function') applyLayers();
            }
            true;
          `);
        }}
        onMessage={(e) => {
          try {
            const msg = JSON.parse(e.nativeEvent.data);
            if (msg.kind === 'state') onChangeState(msg.state);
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
